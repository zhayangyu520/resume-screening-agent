"""筛选任务执行器：串起 WP-02 解析、WP-03 抽取、WP-04 JD 和 WP-05 排序并落库。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.agent.prompts.registry import get_active_prompt
from app.core.config import settings
from app.core.request_context import get_trace_id
from app.core.storage import read_bytes
from app.models.job import Job, JobVersion
from app.models.resume import Resume, ResumeBatch, ResumeVersion, StoredFile
from app.models.screening import Evidence, ScreeningTask
from app.models.screening import ScreeningResult as ScreeningResultRow
from app.schemas.contracts import (
    HumanDisposition,
    ParsedJD,
    ParseStatus,
    RankingCandidateView,
    ResumeParsed,
    ScreeningEligibility,
    ScreeningResult,
    TaskStatus,
)
from app.services.audit import record_audit_event
from app.services.extraction import extract_resume
from app.services.jd import parse_jd
from app.services.parsing import parse_document
from app.services.rules import rank_candidates

logger = logging.getLogger(__name__)


def _resume_prompt_version() -> str:
    """返回当前配置选中的简历抽取 Prompt 版本。"""

    return get_active_prompt("resume_extraction", settings.resume_prompt_version).version


@dataclass(frozen=True)
class ScreeningRunSummary:
    """Worker 执行摘要，不包含简历原文或敏感信息。"""

    task_code: str
    status: str
    total: int
    completed: int
    failed: int
    result_count: int
    duration_ms: int = 0
    resume_pipeline_ms: int = 0
    rank_persist_ms: int = 0


def _task_is_cancelled(db: Session, task_id: int) -> bool:
    """使用独立只读查询检查取消状态，避免自动 flush 未提交的解析中间结果。"""

    with db.no_autoflush:
        status = db.scalar(select(ScreeningTask.status).where(ScreeningTask.id == task_id))
    return status == TaskStatus.CANCELLED.value


def _candidate_code(file: StoredFile) -> str:
    """由文件业务编号生成稳定的候选人编码，保证 Worker 重试不重复建人。"""

    return f"CAND-{file.file_code}"


def _get_or_create_resume_version(
    db: Session,
    file: StoredFile,
) -> tuple[Resume, ResumeVersion]:
    """按文件找到或创建候选人和版本 1，支持任务重试复用已解析结果。"""

    if file.batch_id is None:
        raise ValueError("文件未关联简历批次")
    candidate_code = _candidate_code(file)
    resume = db.scalar(select(Resume).where(Resume.candidate_code == candidate_code))
    if resume is None:
        resume = Resume(
            candidate_code=candidate_code,
            batch_id=file.batch_id,
            current_version_no=1,
        )
        db.add(resume)
        db.flush()
    version = db.scalar(
        select(ResumeVersion).where(
            ResumeVersion.resume_id == resume.id,
            ResumeVersion.version_no == resume.current_version_no,
        )
    )
    if version is None:
        version = ResumeVersion(
            resume_id=resume.id,
            version_no=resume.current_version_no,
            source_file_id=file.id,
            parsed_json=None,
            parse_status="pending",
            missing_fields_json=None,
            model_version=settings.llm_model,
            prompt_version=_resume_prompt_version(),
        )
        db.add(version)
        db.flush()
    return resume, version


def _existing_parsed(version: ResumeVersion) -> ResumeParsed | None:
    """只有已经完成解析的版本才复用，失败版本允许 Worker 重试。"""

    if not isinstance(version.parsed_json, dict):
        return None
    if version.parse_status not in {
        ParseStatus.SUCCESS.value,
        ParseStatus.PARTIAL.value,
        ParseStatus.NEEDS_MANUAL_REVIEW.value,
    }:
        return None
    try:
        return ResumeParsed.model_validate(version.parsed_json)
    except ValidationError:
        return None


def _mark_resume_failed(db: Session, version: ResumeVersion, reason: str) -> None:
    """记录单份简历解析失败；不把底层异常文本或简历正文写入数据库。"""

    version.parsed_json = None
    version.parse_status = ParseStatus.FAILED.value
    version.missing_fields_json = ["parse_failed"]
    version.model_version = settings.llm_model
    version.prompt_version = _resume_prompt_version()
    db.flush()


def _load_resume(
    db: Session,
    file: StoredFile,
    *,
    file_reader: Callable[[str], bytes],
) -> tuple[Resume, ResumeVersion, ResumeParsed | None, str | None]:
    """读取 MinIO 文件并执行 WP-02/WP-03；已有版本则直接复用。"""

    resume, version = _get_or_create_resume_version(db, file)
    existing = _existing_parsed(version)
    if existing is not None:
        return resume, version, existing, None

    try:
        content = file_reader(file.object_key)
    except Exception as exc:  # 对象存储失败应在单候选人级别降级为人工复核
        _mark_resume_failed(db, version, f"file_read_failed:{type(exc).__name__}")
        return resume, version, None, "file_read_failed"

    try:
        document = parse_document(file.original_name, content)
        parsed = extract_resume(document, f"{resume.candidate_code}:v{version.version_no}")
    except Exception as exc:
        _mark_resume_failed(db, version, f"parse_failed:{type(exc).__name__}")
        return resume, version, None, "parse_failed"

    version.parsed_json = parsed.model_dump(mode="json")
    version.parse_status = parsed.parse_status.value
    version.missing_fields_json = parsed.missing_fields
    version.model_version = settings.llm_model
    version.prompt_version = _resume_prompt_version()
    db.flush()
    if parsed.parse_status == ParseStatus.FAILED:
        return resume, version, None, "parse_failed"
    return resume, version, parsed, None


def _candidate_view(
    resume: Resume,
    version: ResumeVersion,
    parsed: ResumeParsed,
) -> RankingCandidateView:
    """把 ResumeParsed 投影为只含能力字段的 RankingCandidateView。"""

    return RankingCandidateView(
        candidate_code=resume.candidate_code,
        resume_version_id=f"{resume.candidate_code}:v{version.version_no}",
        education=parsed.education,
        experiences=parsed.experiences,
        projects=parsed.projects,
        skills=parsed.skills,
        certificates=parsed.certificates,
    )


def _manual_review_result(task: ScreeningTask, candidate_code: str) -> ScreeningResult:
    """解析失败的候选人进入人工复核，不参与正常打分和排序。"""

    return ScreeningResult(
        result_id=f"RESULT-MANUAL-{candidate_code}-{task.task_code}",
        task_id=task.task_code,
        candidate_code=candidate_code,
        eligibility=ScreeningEligibility.REVIEW_REQUIRED,
        human_disposition=HumanDisposition.UNREVIEWED,
        scores=None,
        evidence_coverage=0.0,
        skill_matches=[],
        hard_conditions=[],
        ranking_reasons=["简历解析失败，需人工复核"],
        profile_summary=None,
        evidence=[],
    )


def _sort_key(result: ScreeningResult) -> tuple[float, float, float, str]:
    total = result.scores.total_score if result.scores else -1.0
    experience = result.scores.experience_score if result.scores else -1.0
    return (-total, -result.evidence_coverage, -experience, result.candidate_code)


def _safe_job(job_version: JobVersion, db: Session) -> ParsedJD:
    """读取任务冻结的 ParsedJD；旧数据没有 JSON 时按原文重新解析但只用于本次执行。"""

    job = db.get(Job, job_version.job_id)
    if job is None:
        raise ValueError("岗位不存在")
    if isinstance(job_version.parsed_jd_json, dict):
        try:
            return ParsedJD.model_validate(job_version.parsed_jd_json)
        except ValidationError:
            pass
    return parse_jd(
        job_version.jd_raw,
        job_id=job.job_code,
        version_no=job_version.version_no,
    )


def _remap_result_items(
    items: list[Any],
    evidence_id_map: dict[str, str],
) -> list[dict[str, Any]]:
    """把结果明细中的原始 EV 编号替换为数据库证据编号。"""

    output: list[dict[str, Any]] = []
    for item in items:
        data = item.model_dump(mode="json")
        data["evidence_ids"] = [
            evidence_id_map.get(evidence_id, evidence_id)
            for evidence_id in data.get("evidence_ids", [])
        ]
        output.append(data)
    return output


def _persist_results(
    db: Session,
    task: ScreeningTask,
    results: list[ScreeningResult],
    version_by_candidate: dict[str, ResumeVersion],
    *,
    replace_all: bool = True,
) -> None:
    """写入任务结果和证据；全量执行覆盖任务，重试仅更新失败候选人的结果。"""

    if replace_all:
        db.execute(delete(Evidence).where(Evidence.task_id == task.id))
        db.execute(delete(ScreeningResultRow).where(ScreeningResultRow.task_id == task.id))
        db.flush()

    for result in results:
        version = version_by_candidate[result.candidate_code]
        scores = result.scores
        row = db.scalar(
            select(ScreeningResultRow).where(
                ScreeningResultRow.task_id == task.id,
                ScreeningResultRow.candidate_code == result.candidate_code,
            )
        )
        preserved_disposition = row.human_disposition if row is not None else None
        if row is None:
            row = ScreeningResultRow(task_id=task.id, candidate_code=result.candidate_code)
            db.add(row)
        else:
            db.execute(delete(Evidence).where(Evidence.result_id == row.id))
        row.resume_version_id = version.id
        row.eligibility = result.eligibility.value
        row.human_disposition = preserved_disposition or result.human_disposition.value
        row.total_score = scores.total_score if scores else None
        row.skill_score = scores.skill_score if scores else None
        row.experience_score = scores.experience_score if scores else None
        row.project_score = scores.project_score if scores else None
        row.evidence_coverage = result.evidence_coverage
        row.ranking_reasons_json = result.ranking_reasons
        row.skill_matches_json = []
        row.hard_conditions_json = []
        row.profile_summary = result.profile_summary
        db.flush()

        evidence_id_map: dict[str, str] = {}
        for ref in result.evidence:
            evidence_row = Evidence(
                task_id=task.id,
                result_id=row.id,
                field_key=ref.field_path,
                quote=ref.quote,
                page_no=ref.page_no,
                paragraph_no=ref.paragraph_no,
                char_start=ref.char_start,
                char_end=ref.char_end,
                source_file_id=version.source_file_id,
                source_file_hash=ref.source_file_hash,
                source_type=ref.source_type.value,
            )
            db.add(evidence_row)
            db.flush()
            evidence_id_map[ref.evidence_id] = f"EVID-{evidence_row.id}"

        row.skill_matches_json = _remap_result_items(result.skill_matches, evidence_id_map)
        row.hard_conditions_json = _remap_result_items(result.hard_conditions, evidence_id_map)
        db.flush()


def _summary_for_existing(task: ScreeningTask, db: Session) -> ScreeningRunSummary:
    count = int(
        db.scalar(
            select(func.count())
            .select_from(ScreeningResultRow)
            .where(ScreeningResultRow.task_id == task.id)
        )
        or 0
    )
    failed = int(
        db.scalar(
            select(func.count())
            .select_from(ScreeningResultRow)
            .where(
                ScreeningResultRow.task_id == task.id,
                ScreeningResultRow.eligibility == ScreeningEligibility.REVIEW_REQUIRED.value,
                ScreeningResultRow.total_score.is_(None),
            )
        )
        or 0
    )
    return ScreeningRunSummary(
        task_code=task.task_code,
        status=task.status,
        total=count,
        completed=count - failed,
        failed=failed,
        result_count=count,
    )


def execute_screening_task(
    db: Session,
    task_id: int,
    *,
    file_reader: Callable[[str], bytes] = read_bytes,
    retry_failed_only: bool = False,
) -> ScreeningRunSummary:
    """执行一次筛选任务：解析、抽取、排序、落库，并返回执行摘要。"""

    started_at = perf_counter()
    task = db.get(ScreeningTask, task_id)
    trace_id = get_trace_id()
    if task is None:
        raise ValueError("筛选任务不存在")
    if task.status in {
        TaskStatus.COMPLETED.value,
        TaskStatus.COMPLETED_WITH_ERRORS.value,
        TaskStatus.CANCELLED.value,
    }:
        return _summary_for_existing(task, db)

    logger.info("screening task started task_id=%s trace_id=%s", task_id, trace_id)
    task.status = TaskStatus.RUNNING.value
    task.progress = 0.05
    task.error_message = None
    db.commit()

    try:
        job_version = db.get(JobVersion, task.job_version_id)
        batch = db.get(ResumeBatch, task.resume_batch_id)
        if job_version is None or batch is None:
            raise ValueError("任务关联的岗位版本或简历批次不存在")

        parsed_jd = _safe_job(job_version, db)
        if retry_failed_only:
            failed_versions = list(
                db.scalars(
                    select(ResumeVersion)
                    .join(
                        ScreeningResultRow, ScreeningResultRow.resume_version_id == ResumeVersion.id
                    )
                    .where(
                        ScreeningResultRow.task_id == task.id,
                        ResumeVersion.parse_status == ParseStatus.FAILED.value,
                    )
                    .order_by(ResumeVersion.id)
                )
            )
            files = [
                file
                for version in failed_versions
                if (file := db.get(StoredFile, version.source_file_id)) is not None
            ]
        else:
            files = list(
                db.scalars(
                    select(StoredFile)
                    .where(StoredFile.batch_id == batch.id)
                    .order_by(StoredFile.id)
                )
            )
        total_files = len(files)
        views: list[RankingCandidateView] = []
        version_by_candidate: dict[str, ResumeVersion] = {}
        manual_results: list[ScreeningResult] = []
        failed_codes: set[str] = set()
        resume_pipeline_ms = 0
        rank_persist_ms = 0

        for index, file in enumerate(files, start=1):
            if _task_is_cancelled(db, task_id):
                db.rollback()
                cancelled_task = db.get(ScreeningTask, task_id)
                if cancelled_task is None:
                    raise ValueError("筛选任务不存在")
                return _summary_for_existing(cancelled_task, db)
            file_started = perf_counter()
            resume, version, parsed, failure = _load_resume(
                db,
                file,
                file_reader=file_reader,
            )
            resume_pipeline_ms += round((perf_counter() - file_started) * 1000)
            version_by_candidate[resume.candidate_code] = version
            if parsed is None:
                failed_codes.add(resume.candidate_code)
                manual_results.append(_manual_review_result(task, resume.candidate_code))
            else:
                views.append(_candidate_view(resume, version, parsed))
            task.progress = 0.05 + 0.75 * (index / max(total_files, 1))
            db.flush()

        if _task_is_cancelled(db, task_id):
            db.rollback()
            cancelled_task = db.get(ScreeningTask, task_id)
            if cancelled_task is None:
                raise ValueError("筛选任务不存在")
            return _summary_for_existing(cancelled_task, db)

        rank_started = perf_counter()
        ranked = rank_candidates(views, parsed_jd, task_id=task.task_code) if views else []
        all_results = sorted([*ranked, *manual_results], key=_sort_key)
        _persist_results(
            db,
            task,
            all_results,
            version_by_candidate,
            replace_all=not retry_failed_only,
        )
        rank_persist_ms = round((perf_counter() - rank_started) * 1000)

        failed_count = (
            int(
                db.scalar(
                    select(func.count())
                    .select_from(ScreeningResultRow)
                    .join(ResumeVersion, ResumeVersion.id == ScreeningResultRow.resume_version_id)
                    .where(
                        ScreeningResultRow.task_id == task.id,
                        ResumeVersion.parse_status == ParseStatus.FAILED.value,
                    )
                )
                or 0
            )
            if retry_failed_only
            else len(failed_codes)
        )
        task.status = (
            TaskStatus.COMPLETED_WITH_ERRORS.value if failed_count else TaskStatus.COMPLETED.value
        )
        task.progress = 1.0
        duration_ms = round((perf_counter() - started_at) * 1000)
        task.error_message = (
            f"{failed_count} 份简历解析失败，已转人工复核" if failed_count else None
        )
        db.flush()
        record_audit_event(
            db,
            actor_id=task.created_by,
            action=(
                "screening_task.completed_with_errors"
                if failed_count
                else "screening_task.completed"
            ),
            entity_type="screening_task",
            entity_id=task.task_code,
            task_id=task.id,
            input_hash=task.input_hash,
            detail_json={
                "total": total_files,
                "completed": total_files - failed_count,
                "failed": failed_count,
                "results": len(all_results),
                "duration_ms": duration_ms,
                "resume_pipeline_ms": resume_pipeline_ms,
                "rank_persist_ms": rank_persist_ms,
            },
            model_version=task.model_version,
            prompt_version=task.prompt_version,
            rule_version=task.rule_version,
            commit=False,
        )
        db.commit()
        logger.info(
            "screening task completed task_code=%s status=%s results=%s duration_ms=%s trace_id=%s",
            task.task_code,
            task.status,
            len(all_results),
            duration_ms,
            trace_id,
        )
        total_results = (
            int(
                db.scalar(
                    select(func.count())
                    .select_from(ScreeningResultRow)
                    .where(ScreeningResultRow.task_id == task.id)
                )
                or 0
            )
            if retry_failed_only
            else len(all_results)
        )
        return ScreeningRunSummary(
            task_code=task.task_code,
            status=task.status,
            total=total_results,
            completed=total_results - failed_count,
            failed=failed_count,
            result_count=total_results,
            duration_ms=duration_ms,
            resume_pipeline_ms=resume_pipeline_ms,
            rank_persist_ms=rank_persist_ms,
        )
    except Exception as exc:
        db.rollback()
        failed_task = db.get(ScreeningTask, task_id)
        if failed_task is not None and failed_task.status != TaskStatus.CANCELLED.value:
            failed_task.status = TaskStatus.FAILED.value
            failed_task.error_message = f"筛选任务执行失败：{type(exc).__name__}"
            db.commit()
        raise
