"""筛选任务执行器：从简历文件到评分结果和原文证据的完整流水线。

职责：
- 读取任务冻结的岗位版本和简历批次；
- 加载原始文件，调用文档解析和结构化抽取；
- 对成功解析的候选人执行规则评分和排序；
- 对单份简历失败做隔离，生成人工复核结果，不中断整个任务；
- 把结果、证据和人工处置状态写入数据库，并记录任务审计；
- 支持取消检查、失败文件增量重试、幂等终态返回和分段耗时统计。

上游调用方：
- app.worker.run_screening_task：Celery Worker 执行主入口；
- tests/test_screening_runner.py、tests/test_jobs_tasks_db.py 等测试。

下游依赖：
- app.services.parsing/extraction/jd/rules：解析、抽取、JD 和排名算法；
- app.core.storage.read_bytes：从 MinIO 读取原始简历；
- app.models.resume/job/screening：批次、版本、任务、结果和证据 ORM；
- app.services.audit.record_audit_event：任务完成/失败审计。
"""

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
    """读取当前启用的简历抽取 Prompt 版本。

    参数：无。
    返回：str，当前 Prompt 注册表中的版本标识。

    【被谁调用】：_get_or_create_resume_version、_mark_resume_failed、_load_resume。
    【调用了谁】：get_active_prompt、settings.resume_prompt_version。
    """

    # Prompt 版本在 Worker 执行时再次读取，测试可通过配置/注册表切换版本进行对照。
    return get_active_prompt("resume_extraction", settings.resume_prompt_version).version


@dataclass(frozen=True)
class ScreeningRunSummary:
    """一次筛选执行的轻量摘要，不包含简历原文或敏感信息。

    职责：向 Worker、日志和测试返回任务编号、状态、成功/失败数量及关键耗时；
    使用不可变 dataclass，避免调用方修改执行结果。
    上游调用方：execute_screening_task、_summary_for_existing。
    下游依赖：无，纯数据对象。
    """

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
    """只读检查任务是否已被用户取消。

    参数：
    - db：当前 Worker 使用的数据库 Session；
    - task_id：screening_tasks 主键。

    返回：
    - bool：任务状态为 cancelled 时返回 True，否则 False。

    【被谁调用】：execute_screening_task 的循环开始和排序前。
    【调用了谁】：Session.scalar、select、TaskStatus.CANCELLED。
    """

    # 使用 no_autoflush 单独执行只读查询，避免把循环中尚未完成的解析状态提前 flush 成半成品。
    with db.no_autoflush:
        status = db.scalar(select(ScreeningTask.status).where(ScreeningTask.id == task_id))
    return status == TaskStatus.CANCELLED.value


def _candidate_code(file: StoredFile) -> str:
    """由 FILE 编号生成稳定的候选人业务编码。

    参数：
    - file：files 表中的原始文件元数据。

    返回：
    - str：形如 CAND-FILE-xxxxxxxxxxxx 的稳定候选人编号。

    【被谁调用】：_get_or_create_resume_version。
    【调用了谁】：无外部依赖，仅做字符串拼接。
    """

    # 候选人与源文件绑定，同一文件被 Worker 重试时得到同一 candidate_code，不会重复建候选人。
    return f"CAND-{file.file_code}"


def _get_or_create_resume_version(
    db: Session,
    file: StoredFile,
) -> tuple[Resume, ResumeVersion]:
    """按文件找到或创建候选人和当前简历版本。

    参数：
    - db：当前任务 Session；
    - file：原始文件元数据，必须已关联简历批次。

    返回：
    - tuple[Resume, ResumeVersion]：候选人主记录及其当前版本。

    【被谁调用】：_load_resume。
    【调用了谁】：_candidate_code、Session.scalar、Session.add/flush。
    """

    if file.batch_id is None:
        raise ValueError("文件未关联简历批次")
    candidate_code = _candidate_code(file)
    # 先按稳定编号查找已有候选人；任务重投或失败文件重试应复用原记录，而不是重复插入。
    resume = db.scalar(select(Resume).where(Resume.candidate_code == candidate_code))
    # 只有首次处理该文件时才创建候选人；flush 仅取得主键，后续版本仍在同一事务中。
    if resume is None:
        resume = Resume(
            candidate_code=candidate_code,
            batch_id=file.batch_id,
            current_version_no=1,
        )
        db.add(resume)
        db.flush()
    # 使用当前版本号定位版本，确保重试复用同一个简历版本，不覆盖历史版本。
    version = db.scalar(
        select(ResumeVersion).where(
            ResumeVersion.resume_id == resume.id,
            ResumeVersion.version_no == resume.current_version_no,
        )
    )
    # 版本不存在时建立 pending 版本，解析完成后由后面写回 parsed_json 和 parse_status。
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
    """读取可复用的已解析简历快照。

    参数：
    - version：ResumeVersion ORM 对象。

    返回：
    - ResumeParsed | None：只有状态有效且 JSON 可校验时才返回对象，否则返回 None。

    【被谁调用】：_load_resume。
    【调用了谁】：ResumeParsed.model_validate。
    """

    # 复用解析结果必须同时满足“JSON 存在、状态允许、模型校验通过”，否则重新解析。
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
    """把单份简历标记为解析失败，供任务继续处理其他文件。

    参数：
    - db：当前任务 Session；
    - version：失败的简历版本；
    - reason：调用方提供的失败分类上下文，不直接保存为原始异常文本。

    返回：
    - None；失败状态在调用方事务中 flush。

    【被谁调用】：_load_resume 的文件读取/解析异常分支。
    【调用了谁】：ResumeVersion 字段赋值、Session.flush。
    """

    # 失败时清空旧的半成品 JSON，统一标记为 FAILED；reason 仅供调用方定位阶段，
    # 不直接把 Python 异常文本写入数据库，避免泄露路径或第三方库细节。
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
    """加载一份简历并完成解析、结构化抽取。

    参数：
    - db：当前任务 Session；
    - file：待解析的原始文件元数据；
    - file_reader：按 object_key 返回字节的可注入读取函数，测试可替换 MinIO。

    返回：
    - tuple[Resume, ResumeVersion, ResumeParsed | None, str | None]：
      候选人、版本、解析结果和失败原因；解析失败时 parsed 为 None。

    【被谁调用】：execute_screening_task 的逐文件循环。
    【调用了谁】：_get_or_create_resume_version、_existing_parsed、_mark_resume_failed、
    parse_document、extract_resume、ResumeVersion 字段写入。
    """

    resume, version = _get_or_create_resume_version(db, file)
    # 第一步：优先复用已经成功/部分成功的解析结果，失败文件才进入真正的读取和模型抽取。
    existing = _existing_parsed(version)
    if existing is not None:
        return resume, version, existing, None

    # 第二步：对象存储不可用时只把当前候选人降级为人工复核，不能让一份坏文件中断整个批次。
    try:
        content = file_reader(file.object_key)
    except Exception as exc:  # 对象存储失败应在单候选人级别降级为人工复核
        _mark_resume_failed(db, version, f"file_read_failed:{type(exc).__name__}")
        return resume, version, None, "file_read_failed"

    # 第三步：解析和抽取同样是单候选人隔离边界；异常会记录安全失败状态后继续下一份简历。
    try:
        document = parse_document(file.original_name, content)
        parsed = extract_resume(document, f"{resume.candidate_code}:v{version.version_no}")
    except Exception as exc:
        _mark_resume_failed(db, version, f"parse_failed:{type(exc).__name__}")
        return resume, version, None, "parse_failed"

    # 第四步：把成功的结构化结果写回当前版本，并保存解析状态、缺失字段和模型/Prompt 版本。
    version.parsed_json = parsed.model_dump(mode="json")
    version.parse_status = parsed.parse_status.value
    version.missing_fields_json = parsed.missing_fields
    version.model_version = settings.llm_model
    version.prompt_version = _resume_prompt_version()
    db.flush()
    # 模型可能返回“解析完成但质量失败”的结果，此时仍不进入排名，交给人工复核。
    if parsed.parse_status == ParseStatus.FAILED:
        return resume, version, None, "parse_failed"
    return resume, version, parsed, None


def _candidate_view(
    resume: Resume,
    version: ResumeVersion,
    parsed: ResumeParsed,
) -> RankingCandidateView:
    """把简历解析结果投影为排名算法需要的候选人视图。

    参数：
    - resume：候选人主记录；
    - version：简历版本；
    - parsed：结构化抽取结果。

    返回：
    - RankingCandidateView：只含教育、经历、项目、技能和证书的能力视图。

    【被谁调用】：execute_screening_task。
    【调用了谁】：RankingCandidateView 构造。
    """

    # 排名视图只投影能力字段，明确排除姓名、联系方式等敏感信息，避免敏感属性参与排序。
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
    """为解析失败的候选人构造人工复核结果。

    参数：
    - task：当前筛选任务；
    - candidate_code：失败候选人编号。

    返回：
    - ScreeningResult：REVIEW_REQUIRED、无评分、无证据的复核占位结果。

    【被谁调用】：execute_screening_task 的解析失败分支。
    【调用了谁】：ScreeningResult、ScreeningEligibility、HumanDisposition。
    """

    # 解析失败不伪造分数或证据，使用 REVIEW_REQUIRED 让用户在人工复核中补录后再处理。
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
    """生成稳定的结果排序键。

    参数：
    - result：一条筛选结果，解析失败时 scores 为 None。

    返回：
    - tuple[float, float, float, str]：负总分、负证据覆盖率、负经验分、候选人编号。

    【被谁调用】：execute_screening_task 对排名结果和人工复核结果统一排序。
    【调用了谁】：ScoreBreakdown 字段访问，无外部服务。
    """
    # 使用负号把“分数越高越靠前”转换成升序；候选人编号作为最终 tie-breaker，保证重跑顺序一致。
    total = result.scores.total_score if result.scores else -1.0
    experience = result.scores.experience_score if result.scores else -1.0
    return (-total, -result.evidence_coverage, -experience, result.candidate_code)


def _safe_job(job_version: JobVersion, db: Session) -> ParsedJD:
    """安全读取任务冻结的 JD 解析结果。

    参数：
    - job_version：任务创建时固定的 JobVersion；
    - db：数据库 Session，用于读取所属岗位编号。

    返回：
    - ParsedJD：版本中的解析快照；旧数据损坏或缺失时按 jd_raw 临时解析。

    【被谁调用】：execute_screening_task。
    【调用了谁】：Session.get(Job)、ParsedJD.model_validate、parse_jd。
    """

    # 版本快照本身包含 job_id；仍读取岗位以确认关联存在，并补全业务 job_code。
    job = db.get(Job, job_version.job_id)
    if job is None:
        raise ValueError("岗位不存在")
    # 优先使用创建任务时冻结的 parsed_jd_json；损坏或旧格式才回退原文解析，
    # 且回退结果只用于本次执行，不回写数据库改变历史版本。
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
    """把结果明细里的临时 EV 编号替换为数据库生成的 EVID 编号。

    参数：
    - items：技能匹配或硬性条件结果对象列表；
    - evidence_id_map：临时 EV 编号到数据库 EVID 编号的映射。

    返回：
    - list[dict[str, Any]]：替换 ID 后的 JSON 可序列化明细。

    【被谁调用】：_persist_results。
    【调用了谁】：model_dump、dict/list 操作。
    """

    # 每条明细中的 evidence_ids 是排名阶段生成的临时 EV 编号；证据落库后才能替换为 EVID 主键。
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
    """把筛选结果和原文证据写入数据库。

    参数：
    - db：当前任务 Session；
    - task：正在执行的任务；
    - results：本次要写入的候选人结果；
    - version_by_candidate：候选人编号到简历版本的映射；
    - replace_all：True 时覆盖整个任务的结果，False 时只更新本次失败重试候选人的结果。

    返回：
    - None；结果和证据由调用方统一 commit。

    【被谁调用】：execute_screening_task。
    【调用了谁】：Session.execute/delete/scalar、ScreeningResultRow、Evidence、
    _remap_result_items、Session.flush。
    """

    # 全量执行时先清旧证据再清结果，避免外键/历史数据残留；
    # 失败文件重试时 replace_all=False，只更新本次重新处理的候选人，保留成功结果。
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
        # 人工处置（如通过/淘汰）必须高于自动重算：重新执行时保留用户已做的判断。
        preserved_disposition = row.human_disposition if row is not None else None
        # 新结果直接插入；已有结果则先删除其旧证据再覆盖评分字段，避免证据与新结果错配。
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
        # flush 让新结果行取得 result_id，后面创建证据时才能写入正确的外键。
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
            # 每条证据 flush 取得数据库 id，建立临时 EV -> 持久化 EVID 的映射，供明细引用。
            db.flush()
            evidence_id_map[ref.evidence_id] = f"EVID-{evidence_row.id}"

        # 明细 JSON 中的 evidence_ids 在这里改成数据库证据编号，前端点击明细时可直接关联原文。
        row.skill_matches_json = _remap_result_items(result.skill_matches, evidence_id_map)
        row.hard_conditions_json = _remap_result_items(result.hard_conditions, evidence_id_map)
        db.flush()


def _summary_for_existing(task: ScreeningTask, db: Session) -> ScreeningRunSummary:
    """根据数据库中已有结果生成幂等返回摘要。

    参数：
    - task：已经处于终态或取消状态的任务；
    - db：数据库 Session。

    返回：
    - ScreeningRunSummary：基于已有结果统计的总数、成功数和失败数。

    【被谁调用】：execute_screening_task 的终态幂等分支和取消分支。
    【调用了谁】：Session.scalar、select、func.count、ScreeningResultRow。
    """
    # 终态任务不重新执行；直接按已有结果统计，保证 Worker 重投时返回稳定的幂等摘要。
    # 幂等返回时按数据库事实统计，不重新加载原始文件；失败结果以“需复核且无分数”识别。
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
    """执行一次完整筛选任务，并返回包含耗时和失败统计的摘要。

    参数：
    - db：Worker 本次尝试使用的数据库 Session；
    - task_id：screening_tasks 主键；
    - file_reader：文件字节读取函数，默认读取 MinIO，测试可注入替身；
    - retry_failed_only：True 时只处理上次解析失败的简历文件。

    返回：
    - ScreeningRunSummary：任务编号、状态、处理总数、成功/失败数和分段耗时。

    【被谁调用】：worker.run_screening_task；筛选执行器相关测试。
    【调用了谁】：_safe_job、_load_resume、_candidate_view、_manual_review_result、
    rank_candidates、_persist_results、record_audit_event、Session 事务方法。
    """

    # 记录总耗时，并把解析阶段与排序/落库阶段拆开，便于性能报告和定位瓶颈。
    started_at = perf_counter()
    task = db.get(ScreeningTask, task_id)
    trace_id = get_trace_id()
    if task is None:
        raise ValueError("筛选任务不存在")
    # 终态/取消任务直接返回已有摘要，保证 Celery 至少一次投递下的执行幂等。
    if task.status in {
        TaskStatus.COMPLETED.value,
        TaskStatus.COMPLETED_WITH_ERRORS.value,
        TaskStatus.CANCELLED.value,
    }:
        return _summary_for_existing(task, db)

    logger.info("screening task started task_id=%s trace_id=%s", task_id, trace_id)
    # 先提交 RUNNING 状态，让 API 和前端能观察到 Worker 已开始执行；0.05 表示刚启动。
    # 这里开始进入任务级异常边界：任何未在单候选人级别吞掉的错误都在 except 中回滚并标记 failed。
    task.status = TaskStatus.RUNNING.value
    task.progress = 0.05
    task.error_message = None
    db.commit()

    try:
        job_version = db.get(JobVersion, task.job_version_id)
        batch = db.get(ResumeBatch, task.resume_batch_id)
        # 任务快照中的岗位版本和批次必须在执行时仍可读取，否则这是数据完整性问题，直接失败。
        if job_version is None or batch is None:
            raise ValueError("任务关联的岗位版本或简历批次不存在")

        # 用冻结版本解析 JD；规则修改产生新版本时，旧任务仍使用旧版本口径。
        parsed_jd = _safe_job(job_version, db)
        # 失败文件重试只选 parse_status=FAILED 的简历；普通任务处理批次内全部文件。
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
        # 为本次执行建立局部集合：成功候选人进入排名，失败候选人进入人工复核，二者最后统一排序。
        total_files = len(files)
        views: list[RankingCandidateView] = []
        version_by_candidate: dict[str, ResumeVersion] = {}
        manual_results: list[ScreeningResult] = []
        failed_codes: set[str] = set()
        resume_pipeline_ms = 0
        rank_persist_ms = 0

        for index, file in enumerate(files, start=1):
            # 每处理一份简历前检查取消；取消时回滚本任务未提交的中间写入，返回当前取消摘要。
            if _task_is_cancelled(db, task_id):
                db.rollback()
                cancelled_task = db.get(ScreeningTask, task_id)
                if cancelled_task is None:
                    raise ValueError("筛选任务不存在")
                return _summary_for_existing(cancelled_task, db)
            file_started = perf_counter()
            # 单份简历解析失败返回 failure 标记而不会抛到外层，从而保证失败隔离。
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
            # 解析阶段最多推进到 0.80，剩余 0.20 留给排名、证据落库和最终审计。
            task.progress = 0.05 + 0.75 * (index / max(total_files, 1))
            db.flush()

        # 全部文件解析完但尚未排名前再次检查取消，避免用户取消后仍写入最终结果。
        if _task_is_cancelled(db, task_id):
            db.rollback()
            cancelled_task = db.get(ScreeningTask, task_id)
            if cancelled_task is None:
                raise ValueError("筛选任务不存在")
            return _summary_for_existing(cancelled_task, db)

        rank_started = perf_counter()
        # 只对成功解析的候选人评分；人工复核占位结果不参与排名算法，只参与最终稳定排序。
        ranked = rank_candidates(views, parsed_jd, task_id=task.task_code) if views else []
        # 成功结果和失败复核结果合并后统一排序，保证前端看到的列表顺序稳定可复现。
        all_results = sorted([*ranked, *manual_results], key=_sort_key)
        # 全量任务替换本任务结果；失败重试只增量更新失败候选人，避免覆盖其他结果。
        _persist_results(
            db,
            task,
            all_results,
            version_by_candidate,
            replace_all=not retry_failed_only,
        )
        rank_persist_ms = round((perf_counter() - rank_started) * 1000)

        # 全量任务用本次 failed_codes 计数；增量重试则查数据库中本任务仍失败的版本数，
        # 这样状态反映重试后的整体结果，而不是只看本次处理的子集。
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
        # TaskStatus 区分“全部成功”和“部分失败但任务已完成”，后者仍可人工复核或失败重试。
        task.status = (
            TaskStatus.COMPLETED_WITH_ERRORS.value if failed_count else TaskStatus.COMPLETED.value
        )
        task.progress = 1.0
        duration_ms = round((perf_counter() - started_at) * 1000)
        task.error_message = (
            f"{failed_count} 份简历解析失败，已转人工复核" if failed_count else None
        )
        db.flush()
        # 完成任务状态、结果和审计使用同一事务；commit=False 由下方统一提交。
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
        # 只有结果、证据、任务状态和审计都准备好后才提交，避免半成品结果对外可见。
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
    # 任务级异常必须回滚未提交结果并把任务标记为 failed；重抛异常供 Worker 决定自动重试/死信。
    except Exception as exc:
        db.rollback()
        failed_task = db.get(ScreeningTask, task_id)
        # 已取消任务不覆盖为 failed；其他异常保留安全的异常类型摘要，避免保存完整堆栈。
        if failed_task is not None and failed_task.status != TaskStatus.CANCELLED.value:
            failed_task.status = TaskStatus.FAILED.value
            failed_task.error_message = f"筛选任务执行失败：{type(exc).__name__}"
            db.commit()
        raise
