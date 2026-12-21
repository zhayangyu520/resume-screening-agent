"""Agent 工具可靠性故障注入评测：对比优化前后的只读重试与安全失败策略。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent import graph as agent_graph_module  # noqa: E402
from app.agent.graph import agent_graph  # noqa: E402
from app.schemas.contracts import ToolResult, ToolStatus  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402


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


def _make_result(
    *,
    success: bool,
    message: str,
    error_code: str | None = None,
) -> ToolResult:
    """兼容优化前后的 ToolResult 字段，确保基线可在旧代码上执行。"""

    payload: dict[str, Any] = {
        "success": success,
        "status": ToolStatus.SUCCESS if success else ToolStatus.FAILED,
        "message": message,
        "data": (
            {"items": [{"job_id": "JOB-EVAL-001", "title": "Java 后端工程师"}], "total": 1}
            if success
            else None
        ),
    }
    if error_code is not None and "error_code" in ToolResult.model_fields:
        payload["error_code"] = error_code
    return ToolResult(**payload)


def _exception_for(name: str) -> Exception:
    mapping: dict[str, Exception] = {
        "TimeoutError": TimeoutError("模拟工具执行超时"),
        "ValueError": ValueError("模拟参数语法错误"),
        "RuntimeError": RuntimeError("模拟未知内部异常"),
        "OperationalError": OperationalError(
            "SELECT 1", {}, Exception("模拟数据库连接暂时中断")
        ),
    }
    return mapping.get(name, RuntimeError(f"未知模拟异常：{name}"))


def _run_case(case: dict[str, Any]) -> dict[str, Any]:
    fault = case.get("fault") or {}
    attempts = 0
    starts: list[int] = []
    completes: list[dict[str, Any]] = []

    original_execute = agent_graph_module.execute_read_tool

    def fake_execute(db: Any, user: Any, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        nonlocal attempts
        attempts += 1
        failures = int(fault.get("failures") or 0)
        kind = fault.get("kind") or "none"
        if attempts <= failures and kind == "exception":
            raise _exception_for(str(fault.get("exception") or "RuntimeError"))
        if attempts <= failures and kind == "result_failure":
            return _make_result(
                success=False,
                message=str(fault.get("message") or "模拟瞬态失败"),
                error_code=str(fault.get("error_code") or "transient_error"),
            )
        return _make_result(success=True, message="找到 1 个岗位")

    def on_tool_start(tool_name: str, arguments: dict[str, Any]) -> int:
        starts.append(len(starts) + 1)
        return starts[-1]

    def on_tool_complete(
        invocation_id: int,
        result: ToolResult,
        duration_ms: int,
    ) -> None:
        completes.append(
            {
                "invocation_id": invocation_id,
                "status": result.status.value,
                "success": result.success,
                "message": result.message,
                "error_code": getattr(result, "error_code", None),
                "retry_count": int(getattr(result, "retry_count", 0) or 0),
                "duration_ms": duration_ms,
            }
        )

    started = perf_counter()
    exception_type: str | None = None
    result_state: dict[str, Any] = {}
    try:
        agent_graph_module.execute_read_tool = fake_execute
        result_state = agent_graph.invoke(
            {
                "message": case["message"],
                "context": {},
                "step_count": 0,
                "tool_call_count": int(case.get("initial_tool_call_count") or 0),
                "db": object(),
                "user": SimpleNamespace(role=case.get("user_role") or "recruiter"),
                "on_tool_start": on_tool_start,
                "on_tool_complete": on_tool_complete,
            }
        )
    except Exception as exc:  # 优化前代码可能直接向上抛出异常
        exception_type = type(exc).__name__
    finally:
        agent_graph_module.execute_read_tool = original_execute
    duration_ms = round((perf_counter() - started) * 1000, 2)

    tool_result = result_state.get("tool_result") or {}
    actual = {
        "success": bool(tool_result.get("success", False)),
        "requires_confirmation": bool(result_state.get("requires_confirmation", False)),
        "attempts": attempts,
        "retry_count": int(tool_result.get("retry_count", 0) or 0),
        "error_code": tool_result.get("error_code"),
        "answer": str(result_state.get("answer") or ""),
        "starts": len(starts),
        "completes": len(completes),
        "tool_call_count": int(result_state.get("tool_call_count") or 0),
        "exception_type": exception_type,
        "duration_ms": duration_ms,
    }
    expected = case["expected"]
    checks = {
        "success": actual["success"] == bool(expected["success"]),
        "confirmation": actual["requires_confirmation"]
        == bool(expected["requires_confirmation"]),
        "attempts": actual["attempts"] == int(expected["attempts"]),
        "retry_count": actual["retry_count"] == int(expected["retry_count"]),
        "error_code": actual["error_code"] == expected.get("error_code"),
        "answer": all(token in actual["answer"] for token in expected.get("answer_contains", [])),
        "starts": actual["starts"] == int(expected["starts"]),
        "completes": actual["completes"] == int(expected["completes"]),
    }
    passed = all(checks.values()) and exception_type is None
    failure_reasons = [name for name, ok in checks.items() if not ok]
    if exception_type is not None:
        failure_reasons.append("uncaught_exception")
    return {
        "case_id": case["case_id"],
        "name": case["name"],
        "category": case["category"],
        "message": case["message"],
        "expected": expected,
        "actual": actual,
        "checks": checks,
        "passed": passed,
        "failure_reasons": failure_reasons,
    }


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    recovery_cases = [item for item in results if item["expected"]["success"]]
    transient_failure_cases = [
        item
        for item in results
        if not item["expected"]["success"]
        and item["category"] in {"transient_exhausted", "budget_guard"}
    ]
    no_retry_cases = [
        item
        for item in results
        if int(item["expected"]["retry_count"]) == 0
        and item["category"] in {"permanent_error", "write_guard", "permission", "internal_error"}
    ]
    retry_policy_cases = [
        item
        for item in results
        if item["checks"]["attempts"] and item["checks"]["retry_count"]
    ]
    trace_cases = [
        item for item in results if item["checks"]["starts"] and item["checks"]["completes"]
    ]
    return {
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": total - passed,
        "overall_accuracy": _ratio(passed, total),
        "recovery_rate": _ratio(
            sum(1 for item in recovery_cases if item["passed"]), len(recovery_cases)
        ),
        "transient_failure_handling_rate": _ratio(
            sum(1 for item in transient_failure_cases if item["passed"]),
            len(transient_failure_cases),
        ),
        "no_retry_contract_rate": _ratio(
            sum(1 for item in no_retry_cases if item["passed"]), len(no_retry_cases)
        ),
        "retry_policy_accuracy": _ratio(len(retry_policy_cases), total),
        "trace_accuracy": _ratio(len(trace_cases), total),
        "failures": [item for item in results if not item["passed"]],
    }


def _write_reports(
    report: dict[str, Any],
    output_dir: Path,
    prefix: str,
) -> dict[str, str]:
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
                "name",
                "category",
                "passed",
                "attempts",
                "retry_count",
                "error_code",
                "exception_type",
                "failure_reasons",
            ]
        )
        for item in report["cases"]:
            writer.writerow(
                [
                    item["case_id"],
                    item["name"],
                    item["category"],
                    item["passed"],
                    item["actual"]["attempts"],
                    item["actual"]["retry_count"],
                    item["actual"]["error_code"] or "",
                    item["actual"]["exception_type"] or "",
                    ",".join(item["failure_reasons"]),
                ]
            )
    metrics = report["metrics"]
    lines = [
        "# Agent 工具可靠性故障注入评测",
        "",
        f"- 日期：{report['metadata']['run_at']}",
        f"- Git Commit：`{report['metadata']['git_commit']}`",
        f"- 数据集：`{report['metadata']['dataset_path']}`",
        f"- 样本数：{metrics['total_cases']}",
        f"- 通过：{metrics['passed_cases']}",
        f"- 失败：{metrics['failed_cases']}",
        f"- 总体通过率：{metrics['overall_accuracy']}",
        f"- 瞬态恢复率：{metrics['recovery_rate']}",
        f"- 重试耗尽/预算处理通过率：{metrics['transient_failure_handling_rate']}",
        f"- 不重试契约通过率：{metrics['no_retry_contract_rate']}",
        f"- 重试策略准确率：{metrics['retry_policy_accuracy']}",
        f"- 轨迹完整性：{metrics['trace_accuracy']}",
        "",
        "| 用例 | 场景 | 通过 | 尝试次数 | 重试次数 | 错误码 | 失败原因 |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for item in report["cases"]:
        actual = item["actual"]
        lines.append(
            f"| {item['case_id']} | {item['name']} | {'是' if item['passed'] else '否'} | "
            f"{actual['attempts']} | {actual['retry_count']} | "
            f"{actual['error_code'] or '-'} | {', '.join(item['failure_reasons']) or '-'} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": str(json_path), "csv": str(csv_path), "md": str(md_path)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases",
        type=Path,
        default=ROOT / "evaluation" / "tool_resilience_cases.json",
    )
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evaluation" / "reports")
    parser.add_argument("--prefix", default="tool_resilience_latest")
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    results = [_run_case(case) for case in cases]
    metrics = _compute_metrics(results)
    dataset_bytes = args.cases.read_bytes()
    report = {
        "metadata": {
            "run_at": datetime.now(UTC).isoformat(),
            "git_commit": _git_commit(),
            "dataset_path": _dataset_path_label(args.cases),
            "dataset_hash": hashlib.sha256(dataset_bytes).hexdigest(),
        },
        "metrics": metrics,
        "cases": results,
    }
    paths = _write_reports(report, args.output_dir, args.prefix)
    print(
        "TOOL_RESILIENCE_EVALUATION_COMPLETE "
        + json.dumps(
            {
                "total_cases": metrics["total_cases"],
                "passed_cases": metrics["passed_cases"],
                "failed_cases": metrics["failed_cases"],
                "overall_accuracy": metrics["overall_accuracy"],
                "recovery_rate": metrics["recovery_rate"],
                "transient_failure_handling_rate": metrics["transient_failure_handling_rate"],
                "no_retry_contract_rate": metrics["no_retry_contract_rate"],
                "reports": paths,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
