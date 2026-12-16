"""指标计算与报告生成单元测试。"""

from __future__ import annotations

import csv
import json

import pytest

from evaluation.config import EvaluationConfigError, load_config
from evaluation.metrics import compute_metrics
from evaluation.report import write_reports


def _case(
    case_id: str,
    case_type: str,
    expected: dict,
    actual: dict,
    passed: bool | None = None,
):
    if passed is None:
        passed = all(actual.get(key) == value for key, value in expected.items())
    return {
        "case_id": case_id,
        "type": case_type,
        "input": {"resume_id": "R-001"},
        "expected": expected,
        "actual": actual,
        "passed": passed,
        "reason": None if passed else "约束不匹配",
    }


def test_empty_results_produce_zero_metrics() -> None:
    metrics = compute_metrics([])
    assert metrics["total_cases"] == 0
    assert metrics["passed_cases"] == 0
    assert metrics["overall_accuracy"] == 0.0
    assert metrics["failures"] == []


def test_all_success_metrics() -> None:
    results = [
        _case(
            "C1",
            "field_extraction",
            {"education.degree": "本科"},
            {"education.degree": "本科"},
        ),
        _case(
            "C2",
            "hard_filter",
            {"hard_condition.education": "pass"},
            {"hard_condition.education": "pass"},
        ),
    ]
    metrics = compute_metrics(results)
    assert metrics["total_cases"] == 2
    assert metrics["passed_cases"] == 2
    assert metrics["failed_cases"] == 0
    assert metrics["overall_accuracy"] == 1.0
    assert metrics["field_extraction"]["precision"] == 1.0
    assert metrics["field_extraction"]["recall"] == 1.0
    assert metrics["field_extraction"]["f1"] == 1.0
    assert metrics["hard_filter"]["accuracy"] == 1.0


def test_partial_failure_and_confusion_metrics() -> None:
    results = [
        _case(
            "C1",
            "field_extraction",
            {"education.degree": "本科"},
            {"education.degree": None},
        ),
        _case(
            "C2",
            "hard_filter",
            {"hard_condition.experience_years": "fail"},
            {"hard_condition.experience_years": "unknown"},
        ),
        _case(
            "C3",
            "degradation",
            {"parse.status": "partial"},
            {"parse.status": "partial"},
        ),
    ]
    metrics = compute_metrics(results)
    assert metrics["passed_cases"] == 1
    assert metrics["failed_cases"] == 2
    assert metrics["overall_accuracy"] == pytest.approx(0.3333)
    assert metrics["field_extraction"]["tp"] == 0
    assert metrics["field_extraction"]["fn"] == 1
    assert (
        metrics["hard_filter"]["condition_confusion"][
            "hard_condition.experience_years"
        ]["unknown"]
        == 1
    )
    assert len(metrics["failures"]) == 2


def test_report_generation_outputs_json_csv_markdown(tmp_path) -> None:
    results = [
        _case(
            "C1",
            "field_extraction",
            {"education.degree": "本科"},
            {"education.degree": "本科"},
        ),
        _case(
            "C2",
            "degradation",
            {"parse.status": "partial"},
            {"parse.status": "success"},
        ),
    ]
    report = {
        "metadata": {
            "run_at": "2026-12-16T00:00:00+00:00",
            "system_version": "0.1.0",
            "git_commit": "abc1234",
            "model_version": "mock-deterministic",
            "prompt_version": "p1",
            "rule_version": "rules-v1",
            "weight_version": "weights-v1",
            "dataset_hash": "hash",
        },
        "metrics": compute_metrics(results),
    }
    paths = write_reports(report, tmp_path)
    assert paths["json"].exists()
    assert paths["csv"].exists()
    assert paths["markdown"].exists()

    parsed = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert parsed["metadata"]["model_version"] == "mock-deterministic"
    with paths["csv"].open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert any(row["metric"] == "overall_accuracy" for row in rows)
    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert "项目自动评测报告" in markdown
    assert "C2" in markdown
    assert "13800138000" not in markdown


def test_config_errors(tmp_path) -> None:
    with pytest.raises(EvaluationConfigError):
        load_config(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("- 1\n- 2\n", encoding="utf-8")
    with pytest.raises(EvaluationConfigError):
        load_config(bad)
