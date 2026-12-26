"""筛选任务结果导出服务：生成 CSV、JSON、PDF，并记录导出审计。

职责：
- 读取已完成任务的冻结快照和完整结果列表；
- 生成中文友好的 CSV、结构化 JSON 和多页 PDF 报告；
- 只输出安全字段，不包含姓名、手机号、邮箱等敏感信息；
- 计算导出文件 SHA256，并写入 screening_task.exported 审计。

上游调用方：app.api.v1.routes.tasks 的 CSV/JSON/PDF 导出接口。
下游依赖：screening_tasks 服务、PyMuPDF、audit 服务、任务/结果 Schema 和模型。
"""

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

# 只有已完成或部分完成的任务才有稳定结果可导出；运行中/取消/失败任务禁止导出。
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
# 每列包含显示标题、实际宽度（点）和最大字符数，PDF 绘制时据此预截断文本。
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
    """一次导出生成的文件内容和响应元数据。

    职责：同时返回二进制内容、媒体类型、下载文件名、格式和行数；
    不可变对象避免路由层在构造响应前意外修改导出结果。
    上游调用方：export_task_results。
    下游依赖：无，纯数据对象。
    """

    content: bytes
    media_type: str
    file_name: str
    export_format: ExportFormat
    row_count: int


@dataclass(frozen=True)
class ExportDataset:
    """导出所需的任务快照、展示元数据和完整结果列表。

    职责：把任务 ORM、任务状态响应、岗位/批次元数据和按稳定顺序排列的结果聚在一起；
    让 CSV、JSON、PDF 三种导出共享同一份数据，避免各自查询产生口径差异。
    上游调用方：_load_export_dataset。
    下游依赖：ScreeningTask、TaskStatusResponse、ScreeningResult。
    """

    task: ScreeningTask
    task_status: TaskStatusResponse
    task_meta: dict[str, Any]
    items: list[ScreeningResult]


def _load_export_dataset(db: Session, task_code: str) -> ExportDataset:
    """读取一个可导出任务的快照、元数据和完整结果。

    参数：
    - db：数据库 Session；
    - task_code：对外 TASK 编号。

    返回：
    - ExportDataset：任务、任务状态、岗位/批次元数据和结果列表。

    【被谁调用】：export_task_results。
    【调用了谁】：get_task_by_code、task_to_response、result_to_schema、Session.get/scalars。
    """

    task = get_task_by_code(db, task_code)
    # 导出前先检查任务终态，运行中的结果可能还在变化，不能生成误导性文件。
    if task.status not in EXPORTABLE_TASK_STATUSES:
        raise TaskServiceError("只有已完成的任务可以导出结果", 409)

    task_status = task_to_response(db, task)
    job_version = db.get(JobVersion, task.job_version_id)
    batch = db.get(ResumeBatch, task.resume_batch_id)
    job = db.get(Job, job_version.job_id) if job_version is not None else None
    if job_version is None or batch is None or job is None:
        raise TaskServiceError("任务关联数据不完整", 500)

    # 与结果页使用相同排序：总分降序、候选人编号升序，保证导出顺序稳定可复现。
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
    # task_meta 同时包含冻结快照和岗位/批次业务编号，CSV/JSON/PDF 都从这里取元数据。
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
    """把可空分数格式化为固定小数位或空字符串。

    参数：
    - value：分数值，允许为 None；
    - digits：保留小数位数，默认 2。

    返回：
    - str：空值返回空字符串，否则返回固定小数格式。

    【被谁调用】：_build_csv、_build_pdf。
    【调用了谁】：f-string 浮点格式化。
    """

    return "" if value is None else f"{value:.{digits}f}"


def _eligibility_label(value: str) -> str:
    """返回系统 eligibility 的中文展示名。

    参数：
    - value：数据库中的 eligibility 字符串。

    返回：
    - str：中文标签；未知值原样返回。

    【被谁调用】：_build_csv、_build_pdf。
    【调用了谁】：ELIGIBILITY_LABELS。
    """

    return ELIGIBILITY_LABELS.get(value, value)


def _disposition_label(value: str) -> str:
    """返回人工处置状态的中文展示名。

    参数：
    - value：数据库中的 human_disposition 字符串。

    返回：
    - str：中文标签；未知值原样返回。

    【被谁调用】：_build_csv、_build_pdf。
    【调用了谁】：DISPOSITION_LABELS。
    """

    return DISPOSITION_LABELS.get(value, value)


def _reason_summary(item: ScreeningResult) -> str:
    """把排序理由列表压缩成单字段中文摘要。

    参数：
    - item：单条筛选结果。

    返回：
    - str：用中文分号连接的排序理由；空列表返回 "-"。

    【被谁调用】：_build_csv、_build_pdf。
    【调用了谁】：list 推导、str.strip、str.join。
    """

    reasons = [reason.strip() for reason in item.ranking_reasons if reason.strip()]
    return "；".join(reasons) if reasons else "-"


def _csv_value(value: Any) -> str:
    """把可空值转换为 CSV 文本，避免写出字符串 None。

    参数：
    - value：任意可序列化值。

    返回：
    - str：空字符串或 str(value)。

    【被谁调用】：_build_csv。
    【调用了谁】：str。
    """

    return "" if value is None else str(value)


def _build_csv(dataset: ExportDataset, exported_at: datetime, actor: CurrentUser) -> bytes:
    """生成带 UTF-8 BOM 的 CSV 导出文件。

    参数：
    - dataset：已加载的导出数据集；
    - exported_at：导出时间；
    - actor：执行导出的当前用户。

    返回：
    - bytes：可直接作为附件下载的 CSV 字节。

    【被谁调用】：export_task_results。
    【调用了谁】：csv.DictWriter、StringIO、_format_score、标签函数、_reason_summary。
    """

    # 人为固定字段顺序，确保不同批次导出的列结构稳定，便于 Excel 和下游程序读取。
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
    # utf-8-sig 带 BOM，Excel 直接打开中文 CSV 时不会出现乱码。
    return output.getvalue().encode("utf-8-sig")


def _build_json(dataset: ExportDataset, exported_at: datetime, actor: CurrentUser) -> bytes:
    """生成包含任务快照、完整结果和证据引用的 JSON 导出文件。

    参数：
    - dataset：已加载的导出数据集；
    - exported_at：导出时间；
    - actor：执行导出的当前用户。

    返回：
    - bytes：UTF-8 编码的 JSON 字节。

    【被谁调用】：export_task_results。
    【调用了谁】：model_dump、json.dumps、result_to_schema 已生成的模型对象。
    """

    items = [
        {"rank_no": rank_no, **item.model_dump(mode="json")}
        for rank_no, item in enumerate(dataset.items, start=1)
    ]
    # JSON 导出带 export_version 和 result_order，便于未来格式升级和结果排序核对。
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
    """限制 PDF 单元格文本长度，防止列宽溢出。

    参数：
    - text：原始文本；
    - max_chars：单元格允许的最大字符数。

    返回：
    - str：去除多余空白并截断/省略后的文本。

    【被谁调用】：_draw_pdf_page_header、_build_pdf。
    【调用了谁】：str.split/join、len、切片。
    """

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
    """在指定 PDF 矩形中绘制一个中文文本单元格。

    参数：
    - page：PyMuPDF 页面对象；
    - rect：单元格矩形区域；
    - text：要绘制的文本；
    - fontsize：字号；
    - color：RGB 颜色元组。

    返回：
    - None；文本直接写入页面。

    【被谁调用】：_draw_pdf_table_header、_build_pdf。
    【调用了谁】：page.insert_textbox、PDF_FONT。
    """

    page.insert_textbox(
        rect,
        text or "-",
        fontname=PDF_FONT,
        fontsize=fontsize,
        color=color,
    )


def _draw_pdf_table_header(page: Any, y: float) -> float:
    """绘制 PDF 表头和列分隔线，并返回第一行数据起始 y。

    参数：
    - page：PyMuPDF 页面；
    - y：表头顶部 y 坐标。

    返回：
    - float：表头下方的下一行 y 坐标。

    【被谁调用】：_build_pdf。
    【调用了谁】：page.draw_rect/draw_line、_draw_pdf_cell、PDF_TABLE_COLUMNS。
    """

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
    """绘制 PDF 首页摘要或续页标题。

    参数：
    - page：PyMuPDF 页面；
    - dataset：导出数据集；
    - exported_at：导出时间；
    - actor：导出用户；
    - page_no：当前页码，从 1 开始。

    返回：
    - float：摘要区域之后表格开始的 y 坐标。

    【被谁调用】：_build_pdf。
    【调用了谁】：page.insert_text、_shorten、_format。
    """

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
    """使用 PyMuPDF 内置中文字体生成可复制文本的多页 PDF。

    参数：
    - dataset：导出数据集；
    - exported_at：导出时间；
    - actor：导出用户。

    返回：
    - bytes：压缩后的 PDF 文件字节。

    【被谁调用】：export_task_results。
    【调用了谁】：pymupdf.open/new_page/load_page、页眉表格绘制函数、document.close。
    """

    # PDF 使用内置中文字体，所有单元格文本提前截断，避免中文换行破坏表格布局。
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
                # 预留底部页脚空间，超出时新建页面并重画表头，避免内容被截断。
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
    # 无论成功还是异常都关闭 PyMuPDF 文档，释放底层文件句柄和内存。
    finally:
        document.close()


def export_task_results(
    db: Session,
    task_code: str,
    *,
    export_format: ExportFormat,
    actor: CurrentUser,
) -> ExportArtifact:
    """按指定格式生成导出文件、写入审计并返回可下载产物。

    参数：
    - db：数据库 Session；
    - task_code：对外 TASK 编号；
    - export_format：csv、json 或 pdf；
    - actor：执行导出的当前用户。

    返回：
    - ExportArtifact：文件字节、MIME、文件名、格式和行数。

    【被谁调用】：tasks 路由的三个导出接口。
    【调用了谁】：_load_export_dataset、_build_csv/_build_json/_build_pdf、
    record_audit_event、hashlib.sha256。
    """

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

    # 导出审计记录格式、行数、文件名和 content SHA256；不把导出正文写进审计表。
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
