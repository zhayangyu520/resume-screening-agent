"""V5 三层意图路由评测：规则、语义相似度和脚本化 LLM 兜底。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent.graph import INTENT_TOOL_MAP, classify_intent  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.services.llm_gateway import warm_default_llm_client  # noqa: E402


def _git_commit() -> str:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        return completed.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        try:
            git_dir = ROOT / ".git"
            head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
            if head.startswith("ref: "):
                head = (git_dir / head[5:]).read_text(encoding="utf-8").strip()
            return head[:7] if head else "unknown"
        except OSError:
            return "unknown"


def _dataset_path_label(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _configure_mode(mode: str) -> dict[str, Any]:
    """切换 V5 层次开关；在 V4 旧代码上属性不存在时保持规则基线不动。"""

    semantic_enabled = mode in {"semantic", "full"}
    llm_enabled = mode == "full"
    originals: dict[str, Any] = {}
    for attr, value in (
        ("agent_semantic_routing_enabled", semantic_enabled),
        ("agent_llm_routing_enabled", llm_enabled),
    ):
        if hasattr(settings, attr):
            originals[attr] = getattr(settings, attr)
            setattr(settings, attr, value)
    return originals


def _restore_mode(originals: dict[str, Any]) -> None:
    for attr, value in originals.items():
        setattr(settings, attr, value)


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile / 100 * len(ordered)))
    return round(ordered[min(len(ordered) - 1, rank - 1)], 4)


def _scripted_router(case_map: dict[str, dict[str, Any]]):
    """测试用假 LLM：只验证兜底接口和阈值，不代表真实模型能力。"""

    def router(message: str, context: dict[str, Any]) -> dict[str, Any]:
        target = case_map.get(message) or {}
        if target.get("llm_intent"):
            return {
                "intent": target["llm_intent"],
                "confidence": 0.92,
                "needs_clarification": False,
                "reason": "scripted fallback for plumbing test",
            }
        return {
            "intent": "unknown",
            "confidence": 0.2,
            "needs_clarification": True,
            "reason": "scripted unknown",
        }

    return router


def _run_case(
    case: dict[str, Any],
    mode: str,
    llm_router: Any | None = None,
) -> dict[str, Any]:
    started = perf_counter()
    state: dict[str, Any] = {
        "message": case["message"],
        "context": case.get("context") or {},
        "user": None,
        "step_count": 0,
    }
    if llm_router is not None:
        state["llm_router"] = llm_router
    result = classify_intent(state)
    latency_ms = round((perf_counter() - started) * 1000, 4)
    actual_intent = str(result.get("intent") or "unknown")
    actual_tool = result.get("tool_name")
    expected_intent = str(case["expected_intent"])
    expected_tool = INTENT_TOOL_MAP.get(expected_intent)  # type: ignore[arg-type]
    source = str(
        result.get("routing_source")
        or ("unknown" if actual_intent == "unknown" else "rule")
    )
    score = result.get("routing_score")
    checks = {
        "intent": actual_intent == expected_intent,
        "tool": actual_tool == expected_tool,
    }
    return {
        "case_id": case["case_id"],
        "category": case["category"],
        "message": case["message"],
        "mode": mode,
        "expected": {"intent": expected_intent, "tool": expected_tool},
        "actual": {
            "intent": actual_intent,
            "tool": actual_tool,
            "routing_source": source,
            "routing_score": score,
            "prompt_tokens": int(result.get("routing_prompt_tokens") or 0),
            "completion_tokens": int(result.get("routing_completion_tokens") or 0),
            "total_tokens": int(result.get("routing_total_tokens") or 0),
            "model_calls": int(result.get("routing_model_calls") or 0),
            "latency_ms": latency_ms,
        },
        "checks": checks,
        "passed": all(checks.values()),
    }


def _compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    intent_ok = sum(1 for item in results if item["checks"]["intent"])
    tool_ok = sum(1 for item in results if item["checks"]["tool"])
    sources: dict[str, int] = {}
    latencies: list[float] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    model_calls = 0
    for item in results:
        source = item["actual"]["routing_source"]
        sources[source] = sources.get(source, 0) + 1
        latencies.append(float(item["actual"]["latency_ms"]))
        prompt_tokens += int(item["actual"].get("prompt_tokens") or 0)
        completion_tokens += int(item["actual"].get("completion_tokens") or 0)
        total_tokens += int(item["actual"].get("total_tokens") or 0)
        model_calls += int(item["actual"].get("model_calls") or 0)
    return {
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": total - passed,
        "overall_accuracy": _ratio(passed, total),
        "intent_accuracy": _ratio(intent_ok, total),
        "tool_selection_accuracy": _ratio(tool_ok, total),
        "routing_source_counts": sources,
        "model_calls": model_calls,
        "token_usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost": round(
                (prompt_tokens / 1_000_000) * settings.llm_input_cost_per_million
                + (completion_tokens / 1_000_000) * settings.llm_output_cost_per_million,
                8,
            ),
        },
        "classification_latency_ms": {
            "mean": round(sum(latencies) / len(latencies), 4) if latencies else 0.0,
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
            "p99": _percentile(latencies, 99),
            "max": round(max(latencies), 4) if latencies else 0.0,
        },
        "failures": [item for item in results if not item["passed"]],
    }


def _write_reports(report: dict[str, Any], output_dir: Path, prefix: str) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{prefix}.json"
    csv_path = output_dir / f"{prefix}.csv"
    md_path = output_dir / f"{prefix}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "case_id",
                "category",
                "mode",
                "passed",
                "expected_intent",
                "actual_intent",
                "routing_source",
                "routing_score",
                "latency_ms",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "model_calls",
            ]
        )
        for item in report["cases"]:
            actual = item["actual"]
            writer.writerow(
                [
                    item["case_id"],
                    item["category"],
                    item["mode"],
                    item["passed"],
                    item["expected"]["intent"],
                    actual["intent"],
                    actual["routing_source"],
                    actual["routing_score"] if actual["routing_score"] is not None else "",
                    actual["latency_ms"],
                    actual.get("prompt_tokens", 0),
                    actual.get("completion_tokens", 0),
                    actual.get("total_tokens", 0),
                    actual.get("model_calls", 0),
                ]
            )
    metrics = report["metrics"]
    lines = [
        "# Agent 三层意图路由评测",
        "",
        f"- 日期：{report['metadata']['run_at']}",
        f"- Git Commit：`{report['metadata']['git_commit']}`",
        f"- 模式：`{report['metadata']['mode']}`",
        f"- 数据集：`{report['metadata']['dataset_path']}`",
        f"- 样本数：{metrics['total_cases']}",
        f"- 通过：{metrics['passed_cases']}",
        f"- 总体通过率：{metrics['overall_accuracy']}",
        f"- 意图准确率：{metrics['intent_accuracy']}",
        f"- 工具选择准确率：{metrics['tool_selection_accuracy']}",
        f"- 路由来源分布：{json.dumps(metrics['routing_source_counts'], ensure_ascii=False)}",
        f"- 分类耗时：平均 {metrics['classification_latency_ms']['mean']} ms / "
        f"P50 {metrics['classification_latency_ms']['p50']} ms / "
        f"P95 {metrics['classification_latency_ms']['p95']} ms / "
        f"P99 {metrics['classification_latency_ms']['p99']} ms / "
        f"Max {metrics['classification_latency_ms']['max']} ms",
        f"- 模型调用次数：{metrics.get('model_calls', 0)}",
        f"- Token Usage：{json.dumps(metrics.get('token_usage', {}), ensure_ascii=False)}",
        "",
        "| 用例 | 分类 | 期望意图 | 实际意图 | 路由来源 | 通过 |",
        "|---|---|---|---|---|---:|",
    ]
    for item in report["cases"]:
        actual = item["actual"]
        lines.append(
            f"| {item['case_id']} | {item['category']} | {item['expected']['intent']} | "
            f"{actual['intent']} | {actual['routing_source']} | "
            f"{'是' if item['passed'] else '否'} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": str(json_path), "csv": str(csv_path), "md": str(md_path)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases",
        type=Path,
        default=ROOT / "evaluation" / "agent_routing_cases.json",
    )
    parser.add_argument("--mode", choices=["rules", "semantic", "full"], default="full")
    parser.add_argument(
        "--llm-provider",
        choices=["scripted", "real"],
        default="scripted",
    )
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evaluation" / "reports")
    parser.add_argument("--prefix", default="agent_routing_latest")
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    case_map = {case["message"]: case for case in cases}
    llm_router: Any | None = None
    if args.mode == "full" and args.llm_provider == "real":
        if settings.llm_mode != "real":
            raise SystemExit("--llm-provider real 需要 LLM_MODE=real")
        if not settings.llm_api_key.strip():
            raise SystemExit("--llm-provider real 需要 LLM_API_KEY")
    elif args.mode == "full":
        llm_router = _scripted_router(case_map)
    originals = _configure_mode(args.mode)
    if args.mode == "full" and args.llm_provider == "real":
        warm_default_llm_client(settings)
    # 预热分词和语义向量，避免首个样本承担初始化抖动。
    classify_intent(
        {
            "message": "你好",
            "context": {},
            "step_count": 0,
            "llm_router": lambda _m, _c: {
                "intent": "unknown",
                "confidence": 0.0,
                "needs_clarification": True,
            },
        }
    )
    try:
        results = [_run_case(case, args.mode, llm_router) for case in cases]
    finally:
        _restore_mode(originals)
    metrics = _compute_metrics(results)
    dataset_bytes = args.cases.read_bytes()
    report = {
        "metadata": {
            "run_at": datetime.now(UTC).isoformat(),
            "git_commit": _git_commit(),
            "mode": args.mode,
            "llm_provider": args.llm_provider,
            "llm_mode": settings.llm_mode,
            "llm_cost_rates": {
                "input_per_million": settings.llm_input_cost_per_million,
                "output_per_million": settings.llm_output_cost_per_million,
            },
            "dataset_path": _dataset_path_label(args.cases),
            "dataset_hash": hashlib.sha256(dataset_bytes).hexdigest(),
        },
        "metrics": metrics,
        "cases": results,
    }
    paths = _write_reports(report, args.output_dir, args.prefix)
    print(
        "AGENT_ROUTING_EVALUATION_COMPLETE "
        + json.dumps(
            {
                "total_cases": metrics["total_cases"],
                "passed_cases": metrics["passed_cases"],
                "overall_accuracy": metrics["overall_accuracy"],
                "intent_accuracy": metrics["intent_accuracy"],
                "tool_selection_accuracy": metrics["tool_selection_accuracy"],
                "llm_provider": args.llm_provider,
                "llm_mode": settings.llm_mode,
                "routing_source_counts": metrics["routing_source_counts"],
                "classification_latency_ms": metrics["classification_latency_ms"],
                "model_calls": metrics["model_calls"],
                "token_usage": metrics["token_usage"],
                "reports": paths,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
