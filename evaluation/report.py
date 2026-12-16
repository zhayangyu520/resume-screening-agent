"""评测报告写出：JSON、CSV、Markdown。"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def _flatten_metrics(report: dict[str, Any]) -> list[tuple[str, str, Any]]:
    metrics = report.get("metrics") or {}
    rows: list[tuple[str, str, Any]] = [
        ("overall", "total_cases", metrics.get("total_cases", 0)),
        ("overall", "passed_cases", metrics.get("passed_cases", 0)),
        ("overall", "failed_cases", metrics.get("failed_cases", 0)),
        ("overall", "overall_accuracy", metrics.get("overall_accuracy", 0.0)),
    ]
    for case_type, stats in (metrics.get("by_type") or {}).items():
        rows.append((f"type:{case_type}", "total", stats.get("total", 0)))
        rows.append((f"type:{case_type}", "passed", stats.get("passed", 0)))
        rows.append((f"type:{case_type}", "accuracy", stats.get("accuracy", 0.0)))
    field = metrics.get("field_extraction") or {}
    for key in ("tp", "fp", "fn", "precision", "recall", "f1"):
        rows.append(("field_extraction", key, field.get(key, 0)))
    rows.append(
        (
            "hard_filter",
            "accuracy",
            (metrics.get("hard_filter") or {}).get("accuracy", 0.0),
        )
    )
    rows.append(
        (
            "ranking_evidence",
            "accuracy",
            (metrics.get("ranking_evidence") or {}).get("accuracy", 0.0),
        )
    )
    rows.append(
        ("fairness", "accuracy", (metrics.get("fairness") or {}).get("accuracy", 0.0))
    )
    rows.append(
        (
            "degradation",
            "accuracy",
            (metrics.get("degradation") or {}).get("accuracy", 0.0),
        )
    )
    return rows


def _write_csv(report: dict[str, Any], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["section", "metric", "value"])
        for section, metric, value in _flatten_metrics(report):
            writer.writerow([section, metric, value])


def _write_markdown(report: dict[str, Any], path: Path) -> None:
    meta = report.get("metadata") or {}
    metrics = report.get("metrics") or {}
    failures = metrics.get("failures") or []
    lines = [
        "# 项目自动评测报告",
        "",
        f"- 运行时间：{meta.get('run_at', '')}",
        f"- 系统版本：{meta.get('system_version', '')}",
        f"- Git Commit：{meta.get('git_commit', 'unknown')}",
        f"- 模型版本：{meta.get('model_version', '')}",
        f"- Prompt 版本：{meta.get('prompt_version', '')}",
        f"- 规则版本：{meta.get('rule_version', '')}",
        f"- 权重版本：{meta.get('weight_version', '')}",
        f"- 数据集哈希：`{meta.get('dataset_hash', '')}`",
        f"- 样本数：{metrics.get('total_cases', 0)}",
        f"- 通过：{metrics.get('passed_cases', 0)}",
        f"- 失败：{metrics.get('failed_cases', 0)}",
        f"- 总体准确率：{metrics.get('overall_accuracy', 0.0)}",
        "",
        "## 1. 总体与分类型指标",
        "",
        "| 类型 | 总数 | 通过 | 失败 | 准确率 |",
        "|---|---:|---:|---:|---:|",
    ]
    for case_type, stats in (metrics.get("by_type") or {}).items():
        lines.append(
            f"| {case_type} | {stats.get('total', 0)} | {stats.get('passed', 0)} | "
            f"{stats.get('failed', 0)} | {stats.get('accuracy', 0.0)} |"
        )
    field = metrics.get("field_extraction") or {}
    hard = metrics.get("hard_filter") or {}
    ranking = metrics.get("ranking_evidence") or {}
    fairness = metrics.get("fairness") or {}
    lines.extend(
        [
            "",
            "## 2. 细项指标",
            "",
            "| 指标 | 数值 |",
            "|---|---:|",
            f"| 字段抽取精确率 | {field.get('precision', 0.0)} |",
            f"| 字段抽取召回率 | {field.get('recall', 0.0)} |",
            f"| 字段抽取 F1 | {field.get('f1', 0.0)} |",
            f"| 硬性过滤准确率 | {hard.get('accuracy', 0.0)} |",
            f"| 排序与证据用例准确率 | {ranking.get('accuracy', 0.0)} |",
            f"| 公平性用例准确率 | {fairness.get('accuracy', 0.0)} |",
            f"| 降级用例准确率 | {(metrics.get('degradation') or {}).get('accuracy', 0.0)} |",
            "",
            "## 3. 失败案例",
            "",
        ]
    )
    if not failures:
        lines.append("无失败案例。")
    else:
        lines.extend(
            [
                "| case_id | type | input | expected | actual | reason |",
                "|---|---|---|---|---|---|",
            ]
        )
        for item in failures:
            lines.append(
                f"| {item.get('case_id')} | {item.get('type')} | "
                f"{json.dumps(item.get('input') or {}, ensure_ascii=False)} | "
                f"{json.dumps(item.get('expected') or {}, ensure_ascii=False)} | "
                f"{json.dumps(item.get('actual') or {}, ensure_ascii=False)} | "
                f"{item.get('reason') or ''} |"
            )
    lines.extend(
        [
            "",
            "## 4. 限制与后续改进",
            "",
            "- 本报告使用固定 `data/evaluations/labels.jsonl` 与固定评测数据，不改写标签。",
            "- 当前为 `LLM_MODE=mock` 的确定性服务评测，不代表真实 DeepSeek 模型表现。",
            "- 失败案例完整保留；失败原因可能是当前系统能力缺口或原标注与实际口径不一致。",
            "- 后续应按失败清单处理，不得删除失败样本。",
            "- Agent 评测未混入 50 条静态标签；Agent 响应可通过",
            "  `scripts/evaluate/measure_performance.py` 单独采集，后续再接入 Agent 指标报告。",
            "- 报告中不包含姓名、电话、邮箱、性别、年龄、籍贯、照片等敏感字段。",
            "",
            "## 5. 复现命令",
            "",
            "```powershell",
            "python scripts/run_evaluation.py --config evaluation/configs/eval_config.yaml",
            "```",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_reports(report: dict[str, Any], output_dir: Path) -> dict[str, Path]:
    """写出 latest.json / latest.csv / latest.md，返回文件路径。"""

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest.json"
    csv_path = output_dir / "latest.csv"
    md_path = output_dir / "latest.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_csv(report, csv_path)
    _write_markdown(report, md_path)
    return {"json": json_path, "csv": csv_path, "markdown": md_path}
