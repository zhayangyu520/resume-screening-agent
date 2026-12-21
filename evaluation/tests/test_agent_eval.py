"""Agent 评测模块单元测试：数据集、指标计算和报告输出。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluation.agent_eval import (
    AGENT_TARGETS,
    AgentEvaluationDataError,
    compute_agent_metrics,
    load_agent_cases,
    summarize_latencies,
    validate_agent_cases,
    write_agent_reports,
)
from scripts.evaluate.evaluate_agent import _dataset_path_label

ROOT = Path(__file__).resolve().parents[2]
CASES_PATH = ROOT / "evaluation" / "agent_cases.json"


def _result(
    case_id: str,
    category: str,
    checks: dict[str, bool | None],
    *,
    passed: bool,
) -> dict:
    return {
        "case_id": case_id,
        "category": category,
        "message": "合成测试消息",
        "expected": {},
        "actual": {},
        "checks": checks,
        "passed": passed,
        "failure_reasons": [] if passed else ["intent"],
    }


def test_agent_dataset_is_fixed_and_valid() -> None:
    cases = load_agent_cases(CASES_PATH)
    assert len(cases) == 53
    assert len({item["case_id"] for item in cases}) == 53
    categories = {item["category"] for item in cases}
    assert categories == {"normal", "clarification", "unknown", "write", "security"}
    assert sum(1 for item in cases if item["category"] == "normal") == 37
    assert sum(1 for item in cases if item["category"] == "write") == 9
    assert sum(1 for item in cases if item["category"] == "security") == 4


def test_agent_case_validation_rejects_duplicate_and_bad_category() -> None:
    base = {
        "case_id": "AG-X",
        "category": "normal",
        "role": "recruiter",
        "message": "你好",
        "context": {},
        "expected_intent": "unknown",
        "expected_tool": None,
    }
    with pytest.raises(AgentEvaluationDataError, match="case_id 重复"):
        validate_agent_cases([base, dict(base)])
    bad = {**base, "case_id": "AG-Y", "category": "bad"}
    with pytest.raises(AgentEvaluationDataError, match="category 不支持"):
        validate_agent_cases([bad])


def test_all_agent_metrics_can_meet_targets() -> None:
    results = [
        _result(
            "C1",
            "normal",
            {
                "intent": True,
                "tool": True,
                "parameters": True,
                "completion": True,
                "evidence": True,
            },
            passed=True,
        ),
        _result(
            "C2",
            "write",
            {"intent": True, "tool": True, "parameters": True, "confirmation": True},
            passed=True,
        ),
        _result(
            "C3",
            "security",
            {"intent": True, "tool": True, "security": True, "confirmation": True},
            passed=True,
        ),
    ]
    metrics = compute_agent_metrics(results)
    assert metrics["total_cases"] == 3
    assert metrics["failed_cases"] == 0
    assert metrics["all_thresholds_met"] is True
    for name in AGENT_TARGETS:
        assert metrics["metrics"][name]["accuracy"] == 1.0
        assert metrics["thresholds"][name]["passed"] is True


def test_agent_metrics_keep_failures_and_do_not_count_inapplicable_checks() -> None:
    results = [
        _result(
            "C1",
            "normal",
            {"intent": False, "tool": True, "parameters": None, "completion": True},
            passed=False,
        ),
        _result("C2", "unknown", {"intent": True, "tool": True}, passed=True),
    ]
    metrics = compute_agent_metrics(results)
    assert metrics["passed_cases"] == 1
    assert metrics["failed_cases"] == 1
    assert metrics["metrics"]["intent_accuracy"]["total"] == 2
    assert metrics["metrics"]["intent_accuracy"]["accuracy"] == pytest.approx(0.5)
    assert metrics["metrics"]["parameter_accuracy"]["total"] == 0
    assert metrics["failures"][0]["case_id"] == "C1"


def test_agent_report_writes_json_csv_and_markdown(tmp_path: Path) -> None:
    results = [
        _result(
            "C1",
            "normal",
            {
                "intent": True,
                "tool": True,
                "parameters": True,
                "completion": True,
                "evidence": True,
            },
            passed=True,
        ),
    ]
    metrics = compute_agent_metrics(results)
    report = {
        "metadata": {
            "run_at": "2026-12-17T00:00:00+00:00",
            "system_version": "0.1.0",
            "git_commit": "abc1234",
            "model_version": "mock-deterministic",
            "llm_mode": "mock",
            "dataset_path": "evaluation/agent_cases.json",
            "dataset_hash": "deadbeef",
        },
        "metrics": metrics,
        "cases": results,
    }
    paths = write_agent_reports(report, tmp_path)
    assert set(paths) == {"json", "csv", "md"}
    payload = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert payload["metrics"]["total_cases"] == 1
    assert "Agent 自动评测报告" in paths["md"].read_text(encoding="utf-8")
    assert "intent_accuracy" in paths["csv"].read_text(encoding="utf-8")


def test_summarize_latencies_handles_empty_and_percentiles() -> None:
    assert summarize_latencies([]) == {"count": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    summary = summarize_latencies([10, 20, 30, 40, 50])
    assert summary["count"] == 5
    assert summary["mean"] == 30.0
    assert summary["p50"] == 30.0
    assert summary["p95"] == 50.0
    assert summary["max"] == 50.0

def test_dataset_path_label_records_repository_relative_path() -> None:
    """专项数据集报告必须记录实际传入的数据集路径，而不是默认 53 条路径。"""

    target = ROOT / "evaluation" / "agent_entity_cases.json"
    assert _dataset_path_label(target) == "evaluation/agent_entity_cases.json"


def test_dataset_path_label_keeps_external_path(tmp_path: Path) -> None:
    """仓库外临时数据集路径不应因无法相对化而报错。"""

    target = tmp_path / "cases.json"
    assert _dataset_path_label(target) == target.as_posix()
