"""V10 LLM 路由并发压力评测：并发闸门、快速回退、延迟和 Token 采样。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent import intent_router as intent_router_module  # noqa: E402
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


def _pct(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile / 100 * len(ordered)))
    return round(ordered[min(len(ordered) - 1, rank - 1)], 4)


def _stats(values: list[float]) -> dict[str, Any]:
    return {
        "count": len(values),
        "mean": round(sum(values) / len(values), 4) if values else 0.0,
        "p50": _pct(values, 50),
        "p95": _pct(values, 95),
        "p99": _pct(values, 99),
        "max": round(max(values), 4) if values else 0.0,
    }


def _run_case(
    case: dict[str, Any],
    llm_router: Any | None,
    active_tracker: dict[str, Any],
    active_lock: threading.Lock,
) -> dict[str, Any]:
    started = perf_counter()
    with active_lock:
        active_tracker["current"] += 1
        active_tracker["max"] = max(active_tracker["max"], active_tracker["current"])
    try:
        state: dict[str, Any] = {
            "message": case["message"],
            "context": case.get("context") or {},
            "conversation_history": [],
            "step_count": 0,
        }
        if llm_router is not None:
            state["llm_router"] = llm_router
        result = classify_intent(state)
    finally:
        with active_lock:
            active_tracker["current"] -= 1
    latency_ms = round((perf_counter() - started) * 1000, 4)
    actual_intent = str(result.get("intent") or "unknown")
    return {
        "case_id": case["case_id"],
        "message": case["message"],
        "expected_intent": case["expected_intent"],
        "actual_intent": actual_intent,
        "routing_source": str(result.get("routing_source") or "unknown"),
        "tool_name": result.get("tool_name"),
        "latency_ms": latency_ms,
        "model_calls": int(result.get("routing_model_calls") or 0),
        "prompt_tokens": int(result.get("routing_prompt_tokens") or 0),
        "completion_tokens": int(result.get("routing_completion_tokens") or 0),
        "total_tokens": int(result.get("routing_total_tokens") or 0),
        "intent_correct": actual_intent == case["expected_intent"],
        "passed": (
            actual_intent == case["expected_intent"]
            and result.get("tool_name") == INTENT_TOOL_MAP.get(case["expected_intent"])
        ),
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
                "message",
                "expected_intent",
                "actual_intent",
                "routing_source",
                "latency_ms",
                "model_calls",
                "total_tokens",
                "passed",
            ]
        )
        for item in report["cases"]:
            writer.writerow(
                [
                    item["case_id"],
                    item["message"],
                    item["expected_intent"],
                    item["actual_intent"],
                    item["routing_source"],
                    item["latency_ms"],
                    item["model_calls"],
                    item["total_tokens"],
                    item["passed"],
                ]
            )
    metrics = report["metrics"]
    lines = [
        "# V10 LLM 路由并发压力评测",
        "",
        f"- 日期：{report['metadata']['run_at']}",
        f"- Git Commit：`{report['metadata']['git_commit']}`",
        f"- Provider：`{report['metadata']['llm_provider']}`",
        f"- 并发任务数：{metrics['concurrency']}",
        f"- 被观察的最大并发任务：{metrics['max_concurrent_tasks']}",
        f"- 被观察的最大 LLM 并发：{metrics['max_in_flight_llm']}",
        f"- 正确意图：{metrics['correct_cases']}/{metrics['total_cases']}",
        f"- 完成通过：{metrics['passed_cases']}/{metrics['total_cases']}",
        f"- 路由来源分布：{json.dumps(metrics['routing_source_counts'], ensure_ascii=False)}",
        f"- 模型调用次数：{metrics['model_calls']}",
        f"- Token Usage：{json.dumps(metrics['token_usage'], ensure_ascii=False)}",
        f"- 延迟：P50 {metrics['latency_ms']['p50']} ms / P95 {metrics['latency_ms']['p95']} ms / "
        f"P99 {metrics['latency_ms']['p99']} ms / Max {metrics['latency_ms']['max']} ms",
        "",
        "| 用例 | 期望意图 | 实际意图 | 路由来源 | 耗时 ms | 模型调用 | 通过 |",
        "|---|---|---|---|---:|---:|---:|",
    ]
    for item in report["cases"]:
        lines.append(
            f"| {item['case_id']} | {item['expected_intent']} | {item['actual_intent']} | "
            f"{item['routing_source']} | {item['latency_ms']} | {item['model_calls']} | "
            f"{'是' if item['passed'] else '否'} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": str(json_path), "csv": str(csv_path), "md": str(md_path)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases",
        type=Path,
        default=ROOT / "evaluation" / "routing_concurrency_cases.json",
    )
    parser.add_argument("--provider", choices=["scripted", "real"], default="scripted")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--max-concurrency", type=int, default=2)
    parser.add_argument("--queue-timeout-ms", type=int, default=50)
    parser.add_argument("--delay-ms", type=int, default=150)
    parser.add_argument("--simulate-failures", type=int, default=0)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evaluation" / "reports")
    parser.add_argument("--prefix", default="routing_concurrency_latest")
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    case_map = {case["message"]: case for case in cases}
    concurrency = max(1, min(32, args.concurrency))
    max_concurrency = max(1, min(32, args.max_concurrency))
    queue_timeout_seconds = max(0.0, args.queue_timeout_ms / 1000.0)
    delay_seconds = max(0.0, args.delay_ms / 1000.0)

    if args.provider == "real":
        if settings.llm_mode != "real":
            raise SystemExit("--provider real 需要 LLM_MODE=real")
        if not settings.llm_api_key.strip():
            raise SystemExit("--provider real 需要 LLM_API_KEY")
        warm_default_llm_client(settings)
        llm_router = None
    else:
        call_lock = threading.Lock()
        call_no = [0]
        active_llm = {"current": 0, "max": 0}

        def scripted_router(message: str, context: dict[str, Any]) -> dict[str, Any]:
            with call_lock:
                call_no[0] += 1
                current_call = call_no[0]
                active_llm["current"] += 1
                active_llm["max"] = max(active_llm["max"], active_llm["current"])
            try:
                if delay_seconds > 0:
                    time.sleep(delay_seconds)
                if current_call <= args.simulate_failures:
                    raise TimeoutError("simulated LLM timeout")
                target = case_map.get(message) or {}
                return {
                    "intent": target.get("llm_intent") or target.get("expected_intent"),
                    "confidence": 0.92,
                    "needs_clarification": False,
                }
            finally:
                with call_lock:
                    active_llm["current"] -= 1

        llm_router = scripted_router

    if hasattr(settings, "agent_llm_router_max_concurrency"):
        settings.agent_llm_router_max_concurrency = max_concurrency
    if hasattr(settings, "agent_llm_router_queue_timeout_seconds"):
        settings.agent_llm_router_queue_timeout_seconds = queue_timeout_seconds
    if hasattr(intent_router_module, "reset_default_router_gate"):
        intent_router_module.reset_default_router_gate()
    if hasattr(intent_router_module, "reset_default_circuit_breaker"):
        intent_router_module.reset_default_circuit_breaker()

    active_tracker = {"current": 0, "max": 0}
    active_lock = threading.Lock()
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        cases_out = list(
            pool.map(
                lambda case: _run_case(case, llm_router, active_tracker, active_lock),
                cases,
            )
        )
    wall_ms = round((perf_counter() - started) * 1000, 4)

    source_counts: dict[str, int] = {}
    latencies: list[float] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    model_calls = 0
    for item in cases_out:
        source = item["routing_source"]
        source_counts[source] = source_counts.get(source, 0) + 1
        latencies.append(float(item["latency_ms"]))
        prompt_tokens += int(item["prompt_tokens"])
        completion_tokens += int(item["completion_tokens"])
        total_tokens += int(item["total_tokens"])
        model_calls += int(item["model_calls"])
    if args.provider == "scripted":
        max_in_flight_llm = int(active_llm["max"])
    else:
        max_in_flight_llm = active_tracker["max"]
    estimated_cost = round(
        (prompt_tokens / 1_000_000) * settings.llm_input_cost_per_million
        + (completion_tokens / 1_000_000) * settings.llm_output_cost_per_million,
        8,
    )
    metrics = {
        "concurrency": concurrency,
        "max_concurrency_limit": (
            max_concurrency
            if hasattr(settings, "agent_llm_router_max_concurrency")
            else None
        ),
        "max_concurrent_tasks": active_tracker["max"],
        "max_in_flight_llm": max_in_flight_llm,
        "total_cases": len(cases_out),
        "correct_cases": sum(1 for item in cases_out if item["intent_correct"]),
        "passed_cases": sum(1 for item in cases_out if item["passed"]),
        "overall_accuracy": round(
            sum(1 for item in cases_out if item["passed"]) / len(cases_out), 4
        ),
        "routing_source_counts": source_counts,
        "model_calls": model_calls,
        "token_usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost": estimated_cost,
        },
        "latency_ms": _stats(latencies),
        "wall_ms": wall_ms,
        "throughput_cases_per_second": round(len(cases_out) / (wall_ms / 1000), 4)
        if wall_ms > 0
        else 0.0,
    }
    report = {
        "metadata": {
            "run_at": datetime.now(UTC).isoformat(),
            "git_commit": _git_commit(),
            "llm_provider": args.provider,
            "llm_mode": settings.llm_mode,
            "delay_ms": args.delay_ms,
            "queue_timeout_ms": args.queue_timeout_ms,
            "simulate_failures": args.simulate_failures,
            "dataset_path": args.cases.resolve().relative_to(ROOT).as_posix(),
            "dataset_hash": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
            "cost_rates": {
                "input_per_million": settings.llm_input_cost_per_million,
                "output_per_million": settings.llm_output_cost_per_million,
            },
        },
        "metrics": metrics,
        "cases": cases_out,
    }
    paths = _write_reports(report, args.output_dir, args.prefix)
    print(
        "ROUTING_CONCURRENCY_EVALUATION_COMPLETE "
        + json.dumps(metrics, ensure_ascii=False, sort_keys=True)
    )
    print(json.dumps(paths, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
