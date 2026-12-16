"""真实 Docker Compose API E2E 冒烟：登录 -> 岗位 -> 上传 MinIO -> Celery 筛选 -> 结果/审计 trace_id。"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from uuid import uuid4

import requests


def _json(response: requests.Response, expected: int) -> dict:
    if response.status_code != expected:
        raise AssertionError(
            f"{response.request.method} {response.url} -> {response.status_code}: {response.text[:500]}"
        )
    return response.json()


def _login(session: requests.Session, base: str, username: str, password: str) -> None:
    response = session.post(
        f"{base}/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    login = _json(response, 200)
    session.headers["Authorization"] = f"Bearer {login['access_token']}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://backend:8000")
    parser.add_argument("--data-dir", type=Path, default=Path("/data"))
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    session = requests.Session()
    _login(session, base, "recruiter", "Recruiter@123")

    jd_raw = (args.data_dir / "jds" / "jd_01_java_backend.md").read_text(encoding="utf-8")
    suffix = str(int(time.time()))
    job = _json(
        session.post(
            f"{base}/api/v1/jobs",
            json={"title": f"E2E Java 后端开发工程师 {suffix}", "jd_raw": jd_raw},
        ),
        201,
    )
    job_code = job["job_id"]
    assert job["parsed_jd"] is not None

    batch = _json(session.post(f"{base}/api/v1/resume-batches", json={}), 201)
    batch_id = batch["id"]
    batch_code = batch["batch_code"]

    upload_names = ["R-001.pdf", "R-015.md"]
    for name in upload_names:
        path = args.data_dir / "resumes" / name
        with path.open("rb") as handle:
            response = session.post(
                f"{base}/api/v1/files/upload",
                data={"batch_id": str(batch_id)},
                files={"file": (name, handle, "application/octet-stream")},
            )
        uploaded = _json(response, 200)
        assert uploaded["status"] == "stored"

    trace_id = f"TRC-{uuid4().hex[:16].upper()}"
    task_response = session.post(
        f"{base}/api/v1/screening-tasks",
        headers={"X-Trace-ID": trace_id},
        json={
            "job_code": job_code,
            "job_version_no": 1,
            "batch_code": batch_code,
            "weight_profile_id": "weights-v1",
            "idempotency_key": f"e2e-compose-{suffix}",
        },
    )
    assert task_response.headers.get("X-Trace-ID") == trace_id
    assert task_response.headers.get("X-Request-ID") == trace_id
    task = _json(task_response, 202)
    task_id = task["task_id"]

    status = task
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        status = _json(session.get(f"{base}/api/v1/screening-tasks/{task_id}"), 200)
        if status["status"] in {"completed", "completed_with_errors", "failed"}:
            break
        time.sleep(1)
    assert status["status"] == "completed", status

    results = _json(
        session.get(
            f"{base}/api/v1/screening-tasks/{task_id}/results",
            params={"page": 1, "page_size": 100},
        ),
        200,
    )
    assert results["total"] == len(upload_names), results
    assert results["items"], results
    first = results["items"][0]
    assert first["evidence"], first
    evidence_ids = {item["evidence_id"] for item in first["evidence"]}
    condition_ids = {
        evidence_id
        for condition in first.get("hard_conditions", [])
        for evidence_id in condition.get("evidence_ids", [])
    }
    assert condition_ids <= evidence_ids, (condition_ids, evidence_ids)

    detail = _json(session.get(f"{base}/api/v1/candidates/{first['candidate_code']}"), 200)
    assert detail["result"]["task_id"] == task_id
    assert detail["resume"]["parse_status"] in {"success", "partial", "needs_manual_review"}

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
    completed_event = completed_events[0]
    assert completed_event["request_id"] == trace_id, completed_event
    assert completed_event["trace_id"] == trace_id, completed_event
    assert completed_event["detail_json"]["trace_id"] == trace_id, completed_event

    print(
        "COMPOSE_E2E",
        f"job={job_code}",
        f"batch={batch_code}",
        f"task={task_id}",
        f"status={status['status']}",
        f"results={results['total']}",
        f"evidence={len(first['evidence'])}",
        f"top={first['candidate_code']}",
        f"eligibility={first['eligibility']}",
        f"score={first['scores']['total_score'] if first['scores'] else None}",
        f"trace_id={trace_id}",
    )


if __name__ == "__main__":
    main()