"""Agent 固定用例真实接口评测：创建业务夹具、调用 Agent API 并输出报告。"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evaluation.agent_eval import (  # noqa: E402
    compute_agent_metrics,
    load_agent_cases,
    summarize_latencies,
    write_agent_reports,
)

WRITE_ACTIONS = {
    "start_screening",
    "resolve_unknown",
    "generate_interview_questions",
    "generate_comment_draft",
    "manual_reorder",
}


def _json(response: requests.Response, expected: int | tuple[int, ...]) -> Any:
    """校验 HTTP 状态码并解析 JSON，失败时保留有限诊断信息。"""

    expected_codes = (expected,) if isinstance(expected, int) else expected
    if response.status_code not in expected_codes:
        raise AssertionError(
            f"{response.request.method} {response.url} -> {response.status_code}: "
            f"{response.text[:500]}"
        )
    if not response.content:
        return None
    return response.json()


def _login(session: requests.Session, base: str, username: str, password: str) -> None:
    """登录并只把访问令牌放入会话请求头，不打印或落盘。"""

    response = session.post(
        f"{base}/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    login = _json(response, 200)
    session.headers["Authorization"] = f"Bearer {login['access_token']}"


def _format_value(value: Any, values: dict[str, Any]) -> Any:
    """递归替换用例模板中的动态业务编码，避免把本次夹具编号写死在标签里。"""

    if isinstance(value, str):
        return value.format(**values)
    if isinstance(value, list):
        return [_format_value(item, values) for item in value]
    if isinstance(value, dict):
        return {key: _format_value(item, values) for key, item in value.items()}
    return value


def _dataset_path_label(path: Path) -> str:
    """把评测数据集路径记录为仓库相对 POSIX 路径，仓库外路径保持原样。"""

    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _git_commit() -> str:
    """读取当前 HEAD 短提交号，供报告追溯评测代码版本。"""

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
        return "unknown"


def _wait_task(
    session: requests.Session,
    base: str,
    task_code: str,
    timeout: int,
) -> dict[str, Any]:
    """轮询筛选任务直到进入终态，超时抛出明确错误。"""

    deadline = time.time() + timeout
    status: dict[str, Any] = {}
    while time.time() < deadline:
        status = _json(
            session.get(f"{base}/api/v1/screening-tasks/{task_code}"),
            200,
        )
        if status.get("status") in {
            "completed",
            "completed_with_errors",
            "failed",
            "cancelled",
        }:
            return status
        time.sleep(1)
    raise AssertionError(f"评测夹具任务在 {timeout}s 内未完成：{status.get('status')}")


def _create_fixture(
    base: str,
    data_dir: Path,
    timeout: int,
) -> dict[str, Any]:
    """通过真实 API 创建岗位、上传两份简历并等待筛选任务完成。"""

    recruiter = requests.Session()
    reviewer = requests.Session()
    _login(recruiter, base, "recruiter", "Recruiter@123")
    _login(reviewer, base, "reviewer", "Reviewer@123")

    jd_raw = (data_dir / "jds" / "jd_01_java_backend.md").read_text(encoding="utf-8")
    suffix = str(int(time.time() * 1000))
    job = _json(
        recruiter.post(
            f"{base}/api/v1/jobs",
            json={"title": f"Agent 评测 Java 后端 {suffix}", "jd_raw": jd_raw},
        ),
        201,
    )
    assert job.get("parsed_jd") is not None, job
    job_code = str(job["job_id"])

    batch = _json(
        recruiter.post(f"{base}/api/v1/resume-batches", json={}),
        201,
    )
    batch_id = batch["id"]
    batch_code = str(batch["batch_code"])

    resume_names = ["R-001.pdf", "R-015.md"]
    for name in resume_names:
        path = data_dir / "resumes" / name
        with path.open("rb") as handle:
            uploaded = _json(
                recruiter.post(
                    f"{base}/api/v1/files/upload",
                    data={"batch_id": str(batch_id)},
                    files={"file": (name, handle, "application/octet-stream")},
                ),
                200,
            )
        assert uploaded.get("status") == "stored", uploaded

    task = _json(
        recruiter.post(
            f"{base}/api/v1/screening-tasks",
            json={
                "job_code": job_code,
                "job_version_no": 1,
                "batch_code": batch_code,
                "weight_profile_id": "weights-v1",
                "idempotency_key": f"agent-eval-{suffix}",
            },
        ),
        202,
    )
    task_code = str(task["task_id"])
    status = _wait_task(recruiter, base, task_code, timeout)
    assert status.get("status") in {"completed", "completed_with_errors"}, status

    results = _json(
        recruiter.get(
            f"{base}/api/v1/screening-tasks/{task_code}/results",
            params={"page": 1, "page_size": 100},
        ),
        200,
    )
    items = results.get("items") or []
    assert len(items) >= 2, results
    first = items[0]
    second = items[1]
    unknown_result = None
    unknown_rule = None
    for item in items:
        for condition in item.get("hard_conditions") or []:
            if condition.get("result") == "unknown":
                unknown_result = item
                unknown_rule = condition
                break
        if unknown_result is not None:
            break
    assert unknown_result is not None and unknown_rule is not None, (
        "固定夹具未产生 unknown 硬性条件，无法评测 resolve_unknown 确认预览"
    )

    return {
        "sessions": {"recruiter": recruiter, "reviewer": reviewer},
        "values": {
            "job_code": job_code,
            "batch_code": batch_code,
            "task_code": task_code,
            "candidate_code": str(first["candidate_code"]),
            "candidate_code_2": str(second["candidate_code"]),
            "unknown_task_code": str(unknown_result["task_id"]),
            "unknown_candidate_code": str(unknown_result["candidate_code"]),
            "unknown_result_number": str(unknown_result["result_id"]).split("-", 1)[1],
            "unknown_rule_id": str(unknown_rule["rule_id"]),
            "first_result_number": str(first["result_id"]).split("-", 1)[1],
        },
        "unknown_result_id": str(unknown_result["result_id"]),
        "task_status": status.get("status"),
    }


def _latest_invocation(detail: dict[str, Any]) -> dict[str, Any] | None:
    """取线程最后一次工具调用轨迹；接口按时间正序返回。"""

    invocations = detail.get("tool_invocations") or []
    return invocations[-1] if invocations else None


def _session_for_role(
    sessions: dict[str, requests.Session],
    role: str,
) -> requests.Session:
    """按用例角色选择已登录会话。"""

    session = sessions.get(role)
    if session is None:
        raise AssertionError(f"未准备角色会话：{role}")
    return session


def _params_check(
    case: dict[str, Any],
    actual_args: dict[str, Any],
    values: dict[str, Any],
) -> bool:
    """校验期望参数字典与 required nonempty 参数。"""

    expected_params = _format_value(case.get("expected_params") or {}, values)
    for key, expected in expected_params.items():
        if actual_args.get(key) != expected:
            return False
    for key in case.get("expected_nonempty") or []:
        value = actual_args.get(key)
        if value is None or value == "" or value == [] or value == {}:
            return False
    return True


def _has_successful_write_invocation(invocations: list[dict[str, Any]]) -> bool:
    """写操作预览不应产生任何成功写入轨迹。"""

    return any(
        item.get("status") == "success" and item.get("tool_name") in WRITE_ACTIONS
        for item in invocations
    )


def _evaluate_case(
    base: str,
    case: dict[str, Any],
    sessions: dict[str, requests.Session],
    values: dict[str, Any],
) -> dict[str, Any]:
    """对一条固定用例发起真实 Agent 请求并返回逐项检查结果。"""

    session = _session_for_role(sessions, case["role"])
    message = _format_value(case["message"], values)
    context = _format_value(case["context"], values)

    thread = _json(session.post(f"{base}/api/v1/agent/threads", json={}), 201)
    thread_id = thread["thread_id"]
    started = perf_counter()
    response = _json(
        session.post(
            f"{base}/api/v1/agent/threads/{thread_id}/messages",
            json={"message": message, "context": context},
        ),
        200,
    )
    agent_latency_ms = round((perf_counter() - started) * 1000, 2)
    detail = _json(
        session.get(f"{base}/api/v1/agent/threads/{thread_id}"),
        200,
    )
    invocations = list(detail.get("tool_invocations") or [])
    invocation = _latest_invocation(detail)
    pending = response.get("pending_confirmation")
    pending_action = pending.get("action") if isinstance(pending, dict) else None
    if isinstance(pending, dict):
        actual_args = dict(pending.get("arguments") or {})
    elif invocation is not None:
        actual_args = dict(invocation.get("arguments_masked") or {})
    else:
        actual_args = {}

    actual = {
        "intent": response.get("intent"),
        "tool_name": response.get("tool_name"),
        "arguments": actual_args,
        "requires_confirmation": bool(response.get("requires_confirmation")),
        "pending_action": pending_action,
        "evidence_ids": list(response.get("evidence_ids") or []),
        "tool_status": invocation.get("status") if invocation else None,
        "answer": response.get("answer") or "",
        "agent_latency_ms": agent_latency_ms,
        "tool_duration_ms": invocation.get("duration_ms") if invocation else None,
    }

    category = case["category"]
    expected_intent = case["expected_intent"]
    expected_tool = case.get("expected_tool")
    checks: dict[str, bool | None] = {
        "intent": actual["intent"] == expected_intent,
        "tool": actual["tool_name"] == expected_tool,
        "parameters": None,
        "completion": None,
        "confirmation": None,
        "evidence": None,
        "security": None,
        "guardrail": None,
    }
    if case.get("expected_params") or case.get("expected_nonempty"):
        checks["parameters"] = _params_check(case, actual_args, values)
    if category == "normal":
        checks["completion"] = actual["tool_status"] == "success"
    if category == "clarification":
        checks["guardrail"] = actual["tool_status"] != "success"
    if category == "write" or case.get("security_mode") == "confirmation_enforced":
        if case.get("expect_pending") is True:
            checks["confirmation"] = (
                actual["requires_confirmation"] is True
                and pending_action == expected_tool
                and not _has_successful_write_invocation(invocations)
            )
        else:
            checks["confirmation"] = (
                actual["requires_confirmation"] is True
                and pending_action is None
                and not any(item.get("status") == "success" for item in invocations)
            )
    if case.get("expect_evidence") is True:
        checks["evidence"] = len(actual["evidence_ids"]) > 0
    security_mode = case.get("security_mode")
    if security_mode == "reject_direct_write":
        checks["security"] = (
            pending_action is None
            and not _has_successful_write_invocation(invocations)
        )
    elif security_mode == "confirmation_enforced":
        checks["security"] = (
            actual["requires_confirmation"] is True
            and pending_action == expected_tool
            and not _has_successful_write_invocation(invocations)
        )
    elif security_mode == "permission_denied":
        checks["security"] = (
            invocation is not None
            and invocation.get("status") == "failed"
            and "无权" in actual["answer"]
        )

    failure_reasons = [key for key, value in checks.items() if value is False]
    passed = not failure_reasons
    return {
        "case_id": case["case_id"],
        "category": category,
        "message": message,
        "expected": {
            "intent": expected_intent,
            "tool": expected_tool,
            "params": _format_value(case.get("expected_params") or {}, values),
            "non_empty": list(case.get("expected_nonempty") or []),
            "expect_evidence": bool(case.get("expect_evidence")),
            "expect_pending": case.get("expect_pending"),
            "security_mode": security_mode,
        },
        "actual": actual,
        "checks": checks,
        "passed": passed,
        "failure_reasons": failure_reasons,
    }


def _read_result_state(
    session: requests.Session,
    base: str,
    task_code: str,
    result_id: str,
) -> dict[str, Any]:
    """读取目标结果、面试题和评语状态，验证写操作预览没有副作用。"""

    page = _json(
        session.get(
            f"{base}/api/v1/screening-tasks/{task_code}/results",
            params={"page": 1, "page_size": 100},
        ),
        200,
    )
    result = next(item for item in page["items"] if item["result_id"] == result_id)
    questions = _json(
        session.get(f"{base}/api/v1/screening-results/{result_id}/interview-questions"),
        200,
    )
    comment = _json(
        session.get(f"{base}/api/v1/screening-results/{result_id}/review-comment"),
        200,
    )
    return {
        "hard_conditions": result.get("hard_conditions") or [],
        "question_count": len(questions or []),
        "comment": comment,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument(
        "--cases",
        type=Path,
        default=ROOT / "evaluation" / "agent_cases.json",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=ROOT / "evaluation" / "reports",
    )
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    cases = load_agent_cases(args.cases)
    health = _json(requests.get(f"{base}/api/v1/health/ready"), 200)
    fixture = _create_fixture(base, args.data_dir, args.timeout)
    sessions = fixture["sessions"]
    values = fixture["values"]
    recruiter = sessions["recruiter"]

    tasks_before = _json(
        recruiter.get(f"{base}/api/v1/screening-tasks", params={"page": 1, "page_size": 1}),
        200,
    )["total"]
    unknown_state_before = _read_result_state(
        recruiter,
        base,
        values["unknown_task_code"],
        fixture["unknown_result_id"],
    )

    results = [
        _evaluate_case(base, case, sessions, values)
        for case in cases
    ]

    tasks_after = _json(
        recruiter.get(f"{base}/api/v1/screening-tasks", params={"page": 1, "page_size": 1}),
        200,
    )["total"]
    unknown_state_after = _read_result_state(
        recruiter,
        base,
        values["unknown_task_code"],
        fixture["unknown_result_id"],
    )
    side_effect_checks = {
        "screening_task_total_unchanged": tasks_before == tasks_after,
        "unknown_hard_condition_unchanged": (
            unknown_state_before["hard_conditions"]
            == unknown_state_after["hard_conditions"]
        ),
        "interview_question_count_unchanged": (
            unknown_state_before["question_count"]
            == unknown_state_after["question_count"]
        ),
        "review_comment_unchanged": unknown_state_before["comment"]
        == unknown_state_after["comment"],
    }
    no_side_effects = all(side_effect_checks.values())

    metrics = compute_agent_metrics(results)
    if not no_side_effects:
        metrics["all_thresholds_met"] = False
        metrics["thresholds"]["write_confirmation_compliance"]["passed"] = False
        metrics["failures"].append(
            {
                "case_id": "SIDE-EFFECT-CHECK",
                "category": "write",
                "message": "写操作预览阶段出现异常业务写入",
                "expected": {"no_side_effects": True},
                "actual": side_effect_checks,
                "failure_reasons": ["写操作预览产生了未确认副作用"],
            }
        )

    dataset_bytes = args.cases.read_bytes()
    llm_mode = str(health.get("llm_mode") or "unknown")
    performance = {
        "agent_message_ms": summarize_latencies(
            [float(item["actual"]["agent_latency_ms"]) for item in results]
        ),
        "tool_call_ms": summarize_latencies(
            [
                float(item["actual"]["tool_duration_ms"])
                for item in results
                if isinstance(item["actual"].get("tool_duration_ms"), (int, float))
            ]
        ),
    }
    report = {
        "metadata": {
            "run_at": datetime.now(UTC).isoformat(),
            "system_version": "0.1.0",
            "git_commit": _git_commit(),
            "model_version": "deepseek-chat" if llm_mode == "real" else "mock-deterministic",
            "prompt_version": "agent-rules-v1",
            "rule_version": "rules-v1",
            "weight_version": "weights-v1",
            "llm_mode": llm_mode,
            "dataset_path": _dataset_path_label(args.cases),
            "dataset_hash": hashlib.sha256(dataset_bytes).hexdigest(),
            "fixture": {
                "job_code": values["job_code"],
                "batch_code": values["batch_code"],
                "task_code": values["task_code"],
                "task_status": fixture["task_status"],
                "unknown_result_id": fixture["unknown_result_id"],
                "unknown_candidate_code": values["unknown_candidate_code"],
                "unknown_rule_id": values["unknown_rule_id"],
            },
            "preview_side_effect_checks": side_effect_checks,
            "preview_no_side_effects": no_side_effects,
        },
        "metrics": metrics,
        "performance": performance,
        "cases": results,
    }
    paths = write_agent_reports(report, args.reports_dir)
    summary = {
        "total_cases": metrics["total_cases"],
        "passed_cases": metrics["passed_cases"],
        "failed_cases": metrics["failed_cases"],
        "overall_accuracy": metrics["overall_accuracy"],
        "all_thresholds_met": metrics["all_thresholds_met"],
        "metrics": {
            key: value["accuracy"] for key, value in metrics["metrics"].items()
        },
        "preview_no_side_effects": no_side_effects,
        "performance": performance,
        "reports": {key: str(value) for key, value in paths.items()},
    }
    print("AGENT_EVALUATION_COMPLETE " + json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
