"""真实 Docker Compose 性能采集：Workbench/Worker 首响与 Agent 工具耗时基线。"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import requests


def _json(response: requests.Response, expected: int) -> dict:
    if response.status_code != expected:
        raise AssertionError(
            f"{response.request.method} {response.url} -> {response.status_code}: {response.text[:500]}"
        )
    return response.json()


def _elapsed_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


def _process_time(response: requests.Response) -> float | None:
    raw = response.headers.get("X-Process-Time-Ms")
    return round(float(raw), 2) if raw else None


def _login(session: requests.Session, base: str, username: str, password: str) -> float:
    started = perf_counter()
    response = session.post(
        f"{base}/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    login = _json(response, 200)
    session.headers["Authorization"] = f"Bearer {login['access_token']}"
    return _elapsed_ms(started)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://backend:8000")
    parser.add_argument("--data-dir", type=Path, default=Path("/data"))
    parser.add_argument("--resume-count", type=int, default=20)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    session = requests.Session()

    metrics: dict = {
        "run_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "llm_mode": "mock",
        "dataset": {
            "jd": "jd_01_java_backend.md",
            "resume_count": args.resume_count,
        },
        "http_ms": {},
        "worker_ms": {},
        "agent_ms": {},
        "verification": {},
    }

    metrics["http_ms"]["login"] = _login(session, base, "recruiter", "Recruiter@123")

    jd_raw = (args.data_dir / "jds" / "jd_01_java_backend.md").read_text(encoding="utf-8")
    suffix = int(time.time() * 1000)
    started = perf_counter()
    job_response = session.post(
        f"{base}/api/v1/jobs",
        json={"title": f"性能采样 Java 后端 {suffix}", "jd_raw": jd_raw},
    )
    metrics["http_ms"]["create_job"] = _elapsed_ms(started)
    metrics["http_ms"]["create_job_server"] = _process_time(job_response)
    job = _json(job_response, 201)
    job_code = job["job_id"]

    started = perf_counter()
    batch_response = session.post(f"{base}/api/v1/resume-batches", json={})
    metrics["http_ms"]["create_batch"] = _elapsed_ms(started)
    batch = _json(batch_response, 201)
    batch_id = batch["id"]
    batch_code = batch["batch_code"]

    resume_dir = args.data_dir / "resumes"
    all_files = sorted(
        path
        for path in resume_dir.iterdir()
        if path.suffix.lower() in {".pdf", ".docx", ".md"}
    )
    selected_files = all_files[: max(1, min(args.resume_count, len(all_files)))]
    upload_times: list[float] = []
    for path in selected_files:
        started = perf_counter()
        with path.open("rb") as handle:
            upload_response = session.post(
                f"{base}/api/v1/files/upload",
                data={"batch_id": str(batch_id)},
                files={"file": (path.name, handle, "application/octet-stream")},
            )
        upload_times.append(_elapsed_ms(started))
        _json(upload_response, 200)
    metrics["dataset"]["resume_count"] = len(selected_files)
    metrics["http_ms"]["upload_total"] = round(sum(upload_times), 2)
    metrics["http_ms"]["upload_avg"] = round(statistics.mean(upload_times), 2)
    metrics["http_ms"]["upload_p95"] = round(
        statistics.quantiles(upload_times, n=20)[18] if len(upload_times) >= 2 else upload_times[0],
        2,
    )

    task_trace_id = f"TRC-{uuid4().hex[:16].upper()}"
    task_started = perf_counter()
    task_response = session.post(
        f"{base}/api/v1/screening-tasks",
        headers={"X-Trace-ID": task_trace_id},
        json={
            "job_code": job_code,
            "job_version_no": 1,
            "batch_code": batch_code,
            "weight_profile_id": "weights-v1",
            "idempotency_key": f"perf-compose-{suffix}",
        },
    )
    metrics["http_ms"]["screening_task_first_response"] = _elapsed_ms(task_started)
    metrics["http_ms"]["screening_task_first_response_server"] = _process_time(task_response)
    task = _json(task_response, 202)
    task_id = task["task_id"]
    assert task_response.headers.get("X-Trace-ID") == task_trace_id

    status = task
    poll_count = 0
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        poll_count += 1
        status = _json(session.get(f"{base}/api/v1/screening-tasks/{task_id}"), 200)
        if status["status"] in {"completed", "completed_with_errors", "failed"}:
            break
        time.sleep(0.2)
    metrics["worker_ms"]["task_completion_wall"] = _elapsed_ms(task_started)
    metrics["worker_ms"]["poll_count"] = poll_count
    metrics["worker_ms"]["status"] = status["status"]
    assert status["status"] in {"completed", "completed_with_errors"}, status

    started = perf_counter()
    results = _json(
        session.get(
            f"{base}/api/v1/screening-tasks/{task_id}/results",
            params={"page": 1, "page_size": 100},
        ),
        200,
    )
    metrics["http_ms"]["results_query"] = _elapsed_ms(started)
    metrics["worker_ms"]["result_count"] = results["total"]
    assert results["items"], results
    first = results["items"][0]

    started = perf_counter()
    detail = _json(session.get(f"{base}/api/v1/candidates/{first['candidate_code']}"), 200)
    metrics["http_ms"]["candidate_detail"] = _elapsed_ms(started)
    assert detail["result"]["task_id"] == task_id

    reviewer = requests.Session()
    _login(reviewer, base, "reviewer", "Reviewer@123")
    audit_logs = _json(
        reviewer.get(
            f"{base}/api/v1/audit-logs",
            params={"task_code": task_id, "page": 1, "page_size": 200},
        ),
        200,
    )
    completed_events = [
        item
        for item in audit_logs["items"]
        if item["action"] in {"screening_task.completed", "screening_task.completed_with_errors"}
    ]
    assert completed_events, audit_logs
    completed_detail = completed_events[0]["detail_json"] or {}
    metrics["worker_ms"]["worker_duration"] = completed_detail.get("duration_ms")
    metrics["worker_ms"]["resume_pipeline"] = completed_detail.get("resume_pipeline_ms")
    metrics["worker_ms"]["rank_persist"] = completed_detail.get("rank_persist_ms")
    metrics["verification"]["task_trace_id"] = task_trace_id
    metrics["verification"]["task_audit_trace_match"] = (
        completed_events[0].get("request_id") == task_trace_id
        and completed_events[0].get("trace_id") == task_trace_id
        and completed_detail.get("trace_id") == task_trace_id
    )
    assert metrics["verification"]["task_audit_trace_match"] is True

    agent_trace_id = f"TRC-{uuid4().hex[:16].upper()}"
    started = perf_counter()
    thread_response = session.post(f"{base}/api/v1/agent/threads")
    metrics["http_ms"]["agent_thread_create"] = _elapsed_ms(started)
    thread = _json(thread_response, 201)
    thread_id = thread["thread_id"]

    started = perf_counter()
    agent_response_http = session.post(
        f"{base}/api/v1/agent/threads/{thread_id}/messages",
        headers={"X-Trace-ID": agent_trace_id},
        json={"message": "搜索 Java 岗位"},
    )
    metrics["http_ms"]["agent_complete"] = _elapsed_ms(started)
    metrics["http_ms"]["agent_server_process"] = _process_time(agent_response_http)
    agent_message = _json(agent_response_http, 200)
    assert agent_response_http.headers.get("X-Trace-ID") == agent_trace_id
    assert agent_message.get("tool_name") == "search_jobs", agent_message

    started = perf_counter()
    thread_detail = _json(session.get(f"{base}/api/v1/agent/threads/{thread_id}"), 200)
    metrics["http_ms"]["agent_thread_detail"] = _elapsed_ms(started)
    tool_invocations = thread_detail.get("tool_invocations") or []
    assert tool_invocations, thread_detail
    latest_tool = tool_invocations[0]
    metrics["agent_ms"]["tool_name"] = latest_tool.get("tool_name")
    metrics["agent_ms"]["tool_status"] = latest_tool.get("status")
    metrics["agent_ms"]["tool_duration"] = latest_tool.get("duration_ms")
    metrics["agent_ms"]["tool_count"] = len(tool_invocations)
    metrics["verification"]["agent_trace_id"] = agent_trace_id
    assert latest_tool.get("duration_ms") is not None

    if args.output:
        args.output.write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("PERFORMANCE_METRICS " + json.dumps(metrics, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()