"""筛选任务结果导出：CSV、JSON、PDF 生成与导出审计。"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from io import StringIO
from typing import Any, Literal

import pymupdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.job import Job, JobVersion
from app.models.resume import ResumeBatch
from app.models.screening import ScreeningResult as ScreeningResultRow
from app.models.screening import ScreeningTask
from app.schemas.auth import CurrentUser
from app.schemas.contracts import ScreeningResult, TaskStatus, TaskStatusResponse
from app.services.audit import record_audit_event
from app.services.screening_tasks import (
    TaskServiceError,
    get_task_by_code,
    result_to_schema,
    task_to_response,
)

ExportFormat = Literal["csv", "json", "pdf"]

EXPORTABLE_TASK_STATUSES = {
    TaskStatus.COMPLETED.value,
    TaskStatus.COMPLETED_WITH_ERRORS.value,
}
ELIGIBILITY_LABELS = {
    "eligible": "主排序",
    "review_required": "待人工确认",
    "rejected": "不匹配",
}
DISPOSITION_LABELS = {
    "unreviewed": "未处理",
    "shortlisted": "已入围",
    "on_hold": "暂缓",
    "rejected_by_human": "人工拒绝",
}
TASK_STATUS_LABELS = {
    TaskStatus.COMPLETED.value: "已完成",
    TaskStatus.COMPLETED_WITH_ERRORS.value: "部分成功",
}
PDF_FONT = "china-s"
PDF_PAGE_WIDTH = 842.0
PDF_PAGE_HEIGHT = 595.0
PDF_MARGIN = 24.0
PDF_ROW_HEIGHT = 28.0
PDF_BOTTOM_LIMIT = 548.0
PDF_TABLE_COLUMNS: tuple[tuple[str, float, int], ...] = (
    ("排名", 28.0, 4),
    ("候选人编号", 184.0, 24),
    ("系统分类", 62.0, 8),
    ("人工处置", 66.0, 10),
    ("总分", 40.0, 7),
    ("技能", 40.0, 7),
    ("经验", 40.0, 7),
    ("项目", 40.0, 7),
    ("覆盖率", 44.0, 7),
    ("证据", 36.0, 5),
    ("主要排序理由", 214.0, 48),
)


@dataclass(frozen=True)
class ExportArtifact:
    """一次导出生成的二进制文件和响应元数据。"""

    content: bytes
    media_type: str
    file_name: str
    export_format: ExportFormat
    row_count: int


@dataclass(frozen=True)
class ExportDataset:
    """导出所需的任务快照、展示元数据和完整结果列表。"""

    task: ScreeningTask
    task_status: TaskStatusResponse
    task_meta: dict[str, Any]
    items: list[ScreeningResult]


def _load_export_dataset(db: Session, task_code: str) -> ExportDataset:
    """读取任务、快照和完整结果；只允许导出已结束且有结果的任务。"""

    task = get_task_by_code(db, task_code)
    if task.status not in EXPORTABLE_TASK_STATUSES:
        raise TaskServiceError("只有已完成的任务可以导出结果", 409)

    task_status = task_to_response(db, task)
    job_version = db.get(JobVersion, task.job_version_id)
    batch = db.get(ResumeBatch, task.resume_batch_id)
    job = db.get(Job, job_version.job_id) if job_version is not None else None
    if job_version is None or batch is None or job is None:
        raise TaskServiceError("任务关联数据不完整", 500)

    rows = list(
        db.scalars(
            select(ScreeningResultRow)
            .where(ScreeningResultRow.task_id == task.id)
            .order_by(
                ScreeningResultRow.total_score.desc(),
                ScreeningResultRow.candidate_code.asc(),
            )
        )
    )
    items = [result_to_schema(db, task.task_code, row) for row in rows]
    task_meta = task_status.model_dump(mode="json")
    task_meta.update(
        {
            "job_code": job.job_code,
            "job_title": job.title,
            "batch_code": batch.batch_code,
        }
    )
    return ExportDataset(
        task=task,
        task_status=task_status,
        task_meta=task_meta,
        items=items,
    )


def _format_score(value: float | None, digits: int = 2) -> str:
    """把可空分项分格式化为空字符串或固定小数位。"""

    return "" if value is None else f"{value:.{digits}f}"


def _eligibility_label(value: str) -> str:
    """返回系统分类的中文展示名。"""

    return ELIGIBILITY_LABELS.get(value, value)


def _disposition_label(value: str) -> str:
    """返回人工处置的中文展示名。"""

    return DISPOSITION_LABELS.get(value, value)


def _reason_summary(item: ScreeningResult) -> str:
    """把排序理由压缩为单字段摘要，保留原始顺序。"""

    reasons = [reason.strip() for reason in item.ranking_reasons if reason.strip()]
    return "；".join(reasons) if reasons else "-"


def _csv_value(value: Any) -> str:
    """将可空值转为 CSV 文本，避免 None 被写成字符串 None。"""

    return "" if value is None else str(value)


def _build_csv(dataset: ExportDataset, exported_at: datetime, actor: CurrentUser) -> bytes:
    """生成 UTF-8 BOM 的 CSV；每个候选人为一行，字段顺序固定。"""

    fieldnames = [
        "task_id",
        "status",
        "job_code",
        "job_title",
        "job_version_id",
        "batch_code",
        "model_version",
        "prompt_version",
        "rule_version",
        "weight_version",
        "input_hash",
        "exported_at",
        "exported_by",
        "exported_by_role",
        "rank_no",
        "result_id",
        "candidate_code",
        "eligibility",
        "eligibility_label",
        "human_disposition",
        "human_disposition_label",
        "total_score",
        "skill_score",
        "experience_score",
        "project_score",
        "skill_weight",
        "experience_weight",
        "project_weight",
        "evidence_coverage",
        "evidence_count",
        "evidence_ids",
        "ranking_reasons",
        "profile_summary",
    ]
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()

    status = dataset.task_meta["status"]
    snapshot = dataset.task_meta["snapshot"]
    for rank_no, item in enumerate(dataset.items, start=1):
        scores = item.scores
        writer.writerow(
            {
                "task_id": dataset.task.task_code,
                "status": status,
                "job_code": dataset.task_meta["job_code"],
                "job_title": dataset.task_meta["job_title"],
                "job_version_id": snapshot["job_version_id"],
                "batch_code": dataset.task_meta["batch_code"],
                "model_version": snapshot["model_version"],
                "prompt_version": snapshot["prompt_version"],
                "rule_version": snapshot["rule_version"],
                "weight_version": snapshot["weight_version"],
                "input_hash": snapshot["input_hash"],
                "exported_at": exported_at.isoformat(),
                "exported_by": actor.username,
                "exported_by_role": actor.role.value,
                "rank_no": rank_no,
                "result_id": item.result_id,
                "candidate_code": item.candidate_code,
                "eligibility": item.eligibility.value,
                "eligibility_label": _eligibility_label(item.eligibility.value),
                "human_disposition": item.human_disposition.value,
                "human_disposition_label": _disposition_label(item.human_disposition.value),
                "total_score": _format_score(scores.total_score if scores else None),
                "skill_score": _format_score(scores.skill_score if scores else None),
                "experience_score": _format_score(scores.experience_score if scores else None),
                "project_score": _format_score(scores.project_score if scores else None),
                "skill_weight": _format_score(scores.skill_weight if scores else None),
                "experience_weight": _format_score(scores.experience_weight if scores else None),
                "project_weight": _format_score(scores.project_weight if scores else None),
                "evidence_coverage": _format_score(item.evidence_coverage, 3),
                "evidence_count": len(item.evidence),
                "evidence_ids": ";".join(ref.evidence_id for ref in item.evidence),
                "ranking_reasons": _reason_summary(item),
                "profile_summary": _csv_value(item.profile_summary),
            }
        )
    return output.getvalue().encode("utf-8-sig")


def _build_json(dataset: ExportDataset, exported_at: datetime, actor: CurrentUser) -> bytes:
    """生成包含任务快照、完整结果和证据引用的 JSON 文件。"""

    items = [
        {"rank_no": rank_no, **item.model_dump(mode="json")}
        for rank_no, item in enumerate(dataset.items, start=1)
    ]
    payload = {
        "export_version": "v1",
        "exported_at": exported_at.isoformat(),
        "exported_by": {
            "user_id": actor.id,
            "username": actor.username,
            "role": actor.role.value,
        },
        "task": dataset.task_meta,
        "result_count": len(items),
        "result_order": "total_score_desc_candidate_code_asc",
        "items": items,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _shorten(text: str, max_chars: int) -> str:
    """限制 PDF 单元格文本长度，避免跨列或溢出。"""

    clean = " ".join((text or "-").split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max(1, max_chars - 1)] + "…"


def _draw_pdf_cell(
    page: Any,
    rect: pymupdf.Rect,
    text: str,
    *,
    fontsize: float = 8.0,
    color: tuple[float, float, float] = (0.12, 0.16, 0.2),
) -> None:
    """在单元格矩形内绘制中文文本；单元格文本已按列宽预截断。"""

    page.insert_textbox(
        rect,
        text or "-",
        fontname=PDF_FONT,
        fontsize=fontsize,
        color=color,
    )


def _draw_pdf_table_header(page: Any, y: float) -> float:
    """绘制表头并返回第一条数据行的起始 y 坐标。"""

    total_width = sum(width for _, width, _ in PDF_TABLE_COLUMNS)
    page.draw_rect(
        pymupdf.Rect(PDF_MARGIN, y, PDF_MARGIN + total_width, y + PDF_ROW_HEIGHT),
        color=(0.72, 0.79, 0.86),
        fill=(0.92, 0.95, 0.98),
        width=0.5,
    )
    x = PDF_MARGIN
    for title, width, _ in PDF_TABLE_COLUMNS:
        rect = pymupdf.Rect(x + 2, y + 4, x + width - 2, y + PDF_ROW_HEIGHT - 2)
        _draw_pdf_cell(page, rect, title, fontsize=8.5, color=(0.08, 0.14, 0.2))
        page.draw_line(
            pymupdf.Point(x, y),
            pymupdf.Point(x, y + PDF_ROW_HEIGHT),
            color=(0.72, 0.79, 0.86),
            width=0.4,
        )
        x += width
    page.draw_line(
        pymupdf.Point(PDF_MARGIN + total_width, y),
        pymupdf.Point(PDF_MARGIN + total_width, y + PDF_ROW_HEIGHT),
        color=(0.72, 0.79, 0.86),
        width=0.4,
    )
    return y + PDF_ROW_HEIGHT


def _draw_pdf_page_header(
    page: Any,
    dataset: ExportDataset,
    exported_at: datetime,
    actor: CurrentUser,
    page_no: int,
) -> float:
    """绘制首页摘要或续页标题，返回表格起始 y 坐标。"""

    task = dataset.task
    task_meta = dataset.task_meta
    snapshot = task_meta["snapshot"]
    if page_no == 1:
        page.insert_text(
            (PDF_MARGIN, 32),
            "智能简历筛选报告",
            fontname=PDF_FONT,
            fontsize=18,
            color=(0.05, 0.15, 0.25),
        )
        status_label = TASK_STATUS_LABELS.get(task.status, task.status)
        lines = [
            f"任务编号：{task.task_code}    任务状态：{status_label}",
            f"岗位：{task_meta['job_code']} · {task_meta['job_title']}",
            f"岗位版本：{snapshot['job_version_id']}    批次：{task_meta['batch_code']}",
            f"模型：{snapshot['model_version']}    Prompt：{snapshot['prompt_version']}",
            f"规则：{snapshot['rule_version']}    权重：{snapshot['weight_version']}",
            (
                f"结果数：{len(dataset.items)}    "
                f"导出时间：{exported_at.strftime('%Y-%m-%d %H:%M:%S UTC')}"
            ),
            f"导出人：{actor.username}（{actor.role.value}）",
        ]
        for index, line in enumerate(lines):
            page.insert_text(
                (PDF_MARGIN, 54 + index * 14),
                _shorten(line, 112),
                fontname=PDF_FONT,
                fontsize=8.5,
                color=(0.2, 0.25, 0.3),
            )
        page.insert_text(
            (PDF_MARGIN, 154),
            "说明：排序与分数均来自任务快照和数据库结果；报告不包含姓名、手机号、邮箱等敏感信息。",
            fontname=PDF_FONT,
            fontsize=8,
            color=(0.35, 0.4, 0.45),
        )
        return 165.0

    page.insert_text(
        (PDF_MARGIN, 32),
        f"智能简历筛选报告（续） · 任务 {task.task_code}",
        fontname=PDF_FONT,
        fontsize=12,
        color=(0.05, 0.15, 0.25),
    )
    return 48.0


def _build_pdf(dataset: ExportDataset, exported_at: datetime, actor: CurrentUser) -> bytes:
    """使用 PyMuPDF 内置中文字体生成可复制文本的多页 PDF 报告。"""

    document = pymupdf.open()
    try:
        page_no = 1
        page = document.new_page(width=PDF_PAGE_WIDTH, height=PDF_PAGE_HEIGHT)
        y = _draw_pdf_table_header(
            page,
            _draw_pdf_page_header(page, dataset, exported_at, actor, page_no),
        )

        if not dataset.items:
            page.insert_textbox(
                pymupdf.Rect(PDF_MARGIN, y + 10, PDF_PAGE_WIDTH - PDF_MARGIN, y + 40),
                "当前任务没有可导出的筛选结果。",
                fontname=PDF_FONT,
                fontsize=10,
                color=(0.35, 0.4, 0.45),
            )
        else:
            for rank_no, item in enumerate(dataset.items, start=1):
                if y + PDF_ROW_HEIGHT > PDF_BOTTOM_LIMIT:
                    page_no += 1
                    page = document.new_page(width=PDF_PAGE_WIDTH, height=PDF_PAGE_HEIGHT)
                    y = _draw_pdf_table_header(
                        page,
                        _draw_pdf_page_header(page, dataset, exported_at, actor, page_no),
                    )

                scores = item.scores
                values = [
                    str(rank_no),
                    item.candidate_code,
                    _eligibility_label(item.eligibility.value),
                    _disposition_label(item.human_disposition.value),
                    _format_score(scores.total_score if scores else None, 1) or "-",
                    _format_score(scores.skill_score if scores else None, 1) or "-",
                    _format_score(scores.experience_score if scores else None, 1) or "-",
                    _format_score(scores.project_score if scores else None, 1) or "-",
                    f"{round(item.evidence_coverage * 100)}%",
                    str(len(item.evidence)),
                    _reason_summary(item),
                ]
                x = PDF_MARGIN
                total_width = sum(width for _, width, _ in PDF_TABLE_COLUMNS)
                page.draw_rect(
                    pymupdf.Rect(PDF_MARGIN, y, PDF_MARGIN + total_width, y + PDF_ROW_HEIGHT),
                    color=(0.82, 0.86, 0.9),
                    width=0.4,
                )
                for (_, width, max_chars), value in zip(
                    PDF_TABLE_COLUMNS, values, strict=True
                ):
                    page.draw_line(
                        pymupdf.Point(x, y),
                        pymupdf.Point(x, y + PDF_ROW_HEIGHT),
                        color=(0.82, 0.86, 0.9),
                        width=0.35,
                    )
                    _draw_pdf_cell(
                        page,
                        pymupdf.Rect(x + 2, y + 4, x + width - 2, y + PDF_ROW_HEIGHT - 2),
                        _shorten(value, max_chars),
                    )
                    x += width
                page.draw_line(
                    pymupdf.Point(PDF_MARGIN + total_width, y),
                    pymupdf.Point(PDF_MARGIN + total_width, y + PDF_ROW_HEIGHT),
                    color=(0.82, 0.86, 0.9),
                    width=0.35,
                )
                y += PDF_ROW_HEIGHT

        page_count = len(document)
        for index in range(1, page_count + 1):
            pdf_page: Any = document.load_page(index - 1)
            pdf_page.insert_text(
                (PDF_MARGIN, 575),
                "本报告由系统生成，所有筛选结果需人工确认；不包含姓名、手机号、邮箱等敏感信息。",
                fontname=PDF_FONT,
                fontsize=7.5,
                color=(0.4, 0.45, 0.5),
            )
            pdf_page.insert_text(
                (PDF_PAGE_WIDTH - PDF_MARGIN - 58, 575),
                f"第 {index}/{page_count} 页",
                fontname=PDF_FONT,
                fontsize=7.5,
                color=(0.4, 0.45, 0.5),
            )
        return bytes(document.tobytes(garbage=4, deflate=True))
    finally:
        document.close()


def export_task_results(
    db: Session,
    task_code: str,
    *,
    export_format: ExportFormat,
    actor: CurrentUser,
) -> ExportArtifact:
    """生成指定格式导出文件，写入审计并返回可下载产物。"""

    dataset = _load_export_dataset(db, task_code)
    exported_at = datetime.now(UTC)
    if export_format == "csv":
        content = _build_csv(dataset, exported_at, actor)
        media_type = "text/csv; charset=utf-8"
        file_name = f"screening_{dataset.task.task_code}_results.csv"
    elif export_format == "json":
        content = _build_json(dataset, exported_at, actor)
        media_type = "application/json; charset=utf-8"
        file_name = f"screening_{dataset.task.task_code}_results.json"
    else:
        content = _build_pdf(dataset, exported_at, actor)
        media_type = "application/pdf"
        file_name = f"screening_{dataset.task.task_code}_report.pdf"

    record_audit_event(
        db,
        actor_id=actor.id,
        action="screening_task.exported",
        entity_type="screening_task",
        entity_id=dataset.task.task_code,
        task_id=dataset.task.id,
        input_hash=dataset.task.input_hash,
        output_hash=sha256(content).hexdigest(),
        detail_json={
            "format": export_format,
            "row_count": len(dataset.items),
            "file_name": file_name,
            "task_status": dataset.task.status,
        },
        model_version=dataset.task.model_version,
        prompt_version=dataset.task.prompt_version,
        rule_version=dataset.task.rule_version,
    )
    return ExportArtifact(
        content=content,
        media_type=media_type,
        file_name=file_name,
        export_format=export_format,
        row_count=len(dataset.items),
    )