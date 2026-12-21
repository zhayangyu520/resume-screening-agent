"""V7 多轮意图路由评测：会话历史、否定表达、混合意图和安全追问。"""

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


def _scripted_router(turn_map: dict[str, dict[str, Any]]):
    def router(message: str, context: dict[str, Any]) -> dict[str, Any]:
        target = turn_map.get(message) or {}
        if target.get("llm_intent"):
            return {
                "intent": target["llm_intent"],
                "confidence": 0.92,
                "needs_clarification": False,
                "reason": "scripted multi-turn fallback",
            }
        return {"intent": "unknown", "confidence": 0.2, "needs_clarification": True}

    return router


def _run_sequence(
    sequence: dict[str, Any],
    mode: str,
    llm_router: Any | None,
) -> dict[str, Any]:
    history: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    for turn in sequence["turns"]:
        started = perf_counter()
        state: dict[str, Any] = {
            "message": turn["message"],
            "context": turn.get("context") or {},
            "conversation_history": history,
            "user": None,
            "step_count": 0,
        }
        if llm_router is not None:
            state["llm_router"] = llm_router
        result = classify_intent(state)
        latency_ms = round((perf_counter() - started) * 1000, 4)
        actual_intent = str(result.get("intent") or "unknown")
        actual_tool = result.get("tool_name")
        expected_intent = str(turn["expected_intent"])
        expected_tool = INTENT_TOOL_MAP.get(expected_intent)  # type: ignore[arg-type]
        source = str(
            result.get("routing_source")
            or ("unknown" if actual_intent == "unknown" else "rule")
        )
        checks = {
            "intent": actual_intent == expected_intent,
            "tool": actual_tool == expected_tool,
        }
        turns.append(
            {
                "sequence_id": sequence["sequence_id"],
                "turn_id": turn["turn_id"],
                "message": turn["message"],
                "mode": mode,
                "expected": {"intent": expected_intent, "tool": expected_tool},
                "actual": {
                    "intent": actual_intent,
                    "tool": actual_tool,
                    "routing_source": source,
                    "routing_score": result.get("routing_score"),
                    "latency_ms": latency_ms,
                    "prompt_tokens": int(result.get("routing_prompt_tokens") or 0),
                    "completion_tokens": int(result.get("routing_completion_tokens") or 0),
                    "total_tokens": int(result.get("routing_total_tokens") or 0),
                    "model_calls": int(result.get("routing_model_calls") or 0),
                },
                "checks": checks,
                "passed": all(checks.values()),
            }
        )
        history.append({"role": "user", "content": turn["message"], "intent": None})
        history.append(
            {
                "role": "assistant",
                "content": f"已识别意图：{actual_intent}",
                "intent": actual_intent,
                "tool_name": actual_tool,
            }
        )
    return {
        "sequence_id": sequence["sequence_id"],
        "name": sequence["name"],
        "turns": turns,
        "passed": all(item["passed"] for item in turns),
    }


def _compute_metrics(sequences: list[dict[str, Any]]) -> dict[str, Any]:
    turns = [turn for sequence in sequences for turn in sequence["turns"]]
    total = len(turns)
    passed = sum(1 for item in turns if item["passed"])
    intent_ok = sum(1 for item in turns if item["checks"]["intent"])
    tool_ok = sum(1 for item in turns if item["checks"]["tool"])
    sources: dict[str, int] = {}
    latencies: list[float] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    model_calls = 0
    llm_latencies: list[float] = []
    for item in turns:
        actual = item["actual"]
        source = actual["routing_source"]
        sources[source] = sources.get(source, 0) + 1
        latencies.append(float(actual["latency_ms"]))
        prompt_tokens += int(actual["prompt_tokens"])
        completion_tokens += int(actual["completion_tokens"])
        total_tokens += int(actual["total_tokens"])
        model_calls += int(actual["model_calls"])
        if int(actual["model_calls"]) > 0:
            llm_latencies.append(float(actual["latency_ms"]))
    return {
        "total_sequences": len(sequences),
        "passed_sequences": sum(1 for sequence in sequences if sequence["passed"]),
        "total_turns": total,
        "passed_turns": passed,
        "failed_turns": total - passed,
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
        "llm_latency_ms": {
            "count": len(llm_latencies),
            "mean": round(sum(llm_latencies) / len(llm_latencies), 4)
            if llm_latencies
            else 0.0,
            "p50": _percentile(llm_latencies, 50),
            "p95": _percentile(llm_latencies, 95),
            "p99": _percentile(llm_latencies, 99),
            "max": round(max(llm_latencies), 4) if llm_latencies else 0.0,
        },
        "failures": [item for item in turns if not item["passed"]],
    }


def _write_reports(report: dict[str, Any], output_dir: Path, prefix: str) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{prefix}.json"
    csv_path = output_dir / f"{prefix}.csv"
    md_path = output_dir / f"{prefix}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    turns = [turn for sequence in report["sequences"] for turn in sequence["turns"]]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "sequence_id",
                "turn_id",
                "message",
                "passed",
                "expected_intent",
                "actual_intent",
                "routing_source",
                "latency_ms",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "model_calls",
            ]
        )
        for item in turns:
            actual = item["actual"]
            writer.writerow(
                [
                    item["sequence_id"],
                    item["turn_id"],
                    item["message"],
                    item["passed"],
                    item["expected"]["intent"],
                    actual["intent"],
                    actual["routing_source"],
                    actual["latency_ms"],
                    actual["prompt_tokens"],
                    actual["completion_tokens"],
                    actual["total_tokens"],
                    actual["model_calls"],
                ]
            )
    metrics = report["metrics"]
    lines = [
        "# V7 多轮意图路由评测",
        "",
        f"- 日期：{report['metadata']['run_at']}",
        f"- Git Commit：`{report['metadata']['git_commit']}`",
        f"- 模式：`{report['metadata']['mode']}`，provider：`{report['metadata']['llm_provider']}`",
        f"- 数据集：`{report['metadata']['dataset_path']}`",
        f"- 序列：{metrics['passed_sequences']}/{metrics['total_sequences']}",
        f"- 轮次：{metrics['passed_turns']}/{metrics['total_turns']}",
        f"- 总体通过率：{metrics['overall_accuracy']}",
        f"- 意图准确率：{metrics['intent_accuracy']}",
        f"- 工具选择准确率：{metrics['tool_selection_accuracy']}",
        f"- 路由来源分布：{json.dumps(metrics['routing_source_counts'], ensure_ascii=False)}",
        f"- 模型调用次数：{metrics['model_calls']}",
        f"- Token Usage：{json.dumps(metrics['token_usage'], ensure_ascii=False)}",
        f"- 分类耗时：平均 {metrics['classification_latency_ms']['mean']} ms / "
        f"P50 {metrics['classification_latency_ms']['p50']} ms / "
        f"P95 {metrics['classification_latency_ms']['p95']} ms / "
        f"P99 {metrics['classification_latency_ms']['p99']} ms / "
        f"Max {metrics['classification_latency_ms']['max']} ms",
        f"- LLM 专属耗时：{metrics['llm_latency_ms']['count']} 次 / "
        f"P50 {metrics['llm_latency_ms']['p50']} ms / "
        f"P95 {metrics['llm_latency_ms']['p95']} ms / "
        f"P99 {metrics['llm_latency_ms']['p99']} ms / "
        f"Max {metrics['llm_latency_ms']['max']} ms",
        "",
        "| 序列 | 轮次 | 期望意图 | 实际意图 | 路由来源 | 通过 |",
        "|---|---|---|---|---|---:|",
    ]
    for item in turns:
        actual = item["actual"]
        lines.append(
            f"| {item['sequence_id']} | {item['turn_id']} | {item['expected']['intent']} | "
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
        default=ROOT / "evaluation" / "agent_multiturn_cases.json",
    )
    parser.add_argument("--mode", choices=["rules", "semantic", "full"], default="full")
    parser.add_argument(
        "--llm-provider",
        choices=["scripted", "real"],
        default="scripted",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evaluation" / "reports")
    parser.add_argument("--prefix", default="agent_multiturn_latest")
    args = parser.parse_args()

    sequences = json.loads(args.cases.read_text(encoding="utf-8"))
    turn_map = {
        turn["message"]: turn
        for sequence in sequences
        for turn in sequence["turns"]
    }
    llm_router: Any | None = None
    if args.mode == "full" and args.llm_provider == "real":
        if settings.llm_mode != "real":
            raise SystemExit("--llm-provider real 需要 LLM_MODE=real")
        if not settings.llm_api_key.strip():
            raise SystemExit("--llm-provider real 需要 LLM_API_KEY")
    elif args.mode == "full":
        llm_router = _scripted_router(turn_map)

    originals = _configure_mode(args.mode)
    if args.mode == "full" and args.llm_provider == "real":
        warm_default_llm_client(settings)
    # 预热语义向量，避免首个轮次承担初始化抖动。
    classify_intent(
        {
            "message": "你好",
            "context": {},
            "conversation_history": [],
            "step_count": 0,
            "llm_router": lambda _m, _c: {
                "intent": "unknown",
                "confidence": 0.0,
                "needs_clarification": True,
            },
        }
    )
    try:
        repeat = max(1, min(10, int(args.repeat)))
        results = []
        for round_index in range(repeat):
            for sequence in sequences:
                result = _run_sequence(sequence, args.mode, llm_router)
                if repeat > 1:
                    result["sequence_id"] = f"{result['sequence_id']}-R{round_index + 1}"
                    result["name"] = f"{result['name']}（第{round_index + 1}轮）"
                    for turn in result["turns"]:
                        turn["sequence_id"] = result["sequence_id"]
                results.append(result)
    finally:
        _restore_mode(originals)
    metrics = _compute_metrics(results)
    dataset_bytes = args.cases.read_bytes()
    report = {
        "metadata": {
            "run_at": datetime.now(UTC).isoformat(),
            "git_commit": _git_commit(),
            "mode": args.mode,
            "repeat": repeat,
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
        "sequences": results,
    }
    paths = _write_reports(report, args.output_dir, args.prefix)
    print(
        "AGENT_MULTITURN_EVALUATION_COMPLETE "
        + json.dumps(
            {
                "passed_sequences": metrics["passed_sequences"],
                "total_sequences": metrics["total_sequences"],
                "passed_turns": metrics["passed_turns"],
                "total_turns": metrics["total_turns"],
                "overall_accuracy": metrics["overall_accuracy"],
                "intent_accuracy": metrics["intent_accuracy"],
                "tool_selection_accuracy": metrics["tool_selection_accuracy"],
                "routing_source_counts": metrics["routing_source_counts"],
                "model_calls": metrics["model_calls"],
                "token_usage": metrics["token_usage"],
                "classification_latency_ms": metrics["classification_latency_ms"],
                "llm_latency_ms": metrics["llm_latency_ms"],
                "llm_provider": args.llm_provider,
                "llm_mode": settings.llm_mode,
                "reports": paths,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
