"""评测指标计算：字段抽取、硬性过滤、排序证据、公平性与降级。"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

CASE_TYPES = (
    "field_extraction",
    "hard_filter",
    "ranking_evidence",
    "fairness",
    "degradation",
)


def _ratio(numerator: int | float, denominator: int | float) -> float:
    if not denominator:
        return 0.0
    return round(float(numerator) / float(denominator), 4)


def _type_stats(results: list[dict[str, Any]], case_type: str) -> dict[str, Any]:
    selected = [item for item in results if item.get("type") == case_type]
    passed = sum(1 for item in selected if item.get("passed") is True)
    return {
        "total": len(selected),
        "passed": passed,
        "failed": len(selected) - passed,
        "accuracy": _ratio(passed, len(selected)),
    }


def _field_counts(results: list[dict[str, Any]]) -> dict[str, int]:
    tp = fp = fn = 0
    for item in results:
        if item.get("type") != "field_extraction":
            continue
        expected = item.get("expected") or {}
        actual = item.get("actual") or {}
        if "education.degree" not in expected:
            continue
        expected_value = expected["education.degree"]
        actual_value = actual.get("education.degree")
        if expected_value is None:
            if actual_value is not None:
                fp += 1
        elif actual_value == expected_value:
            tp += 1
        else:
            fn += 1
            if actual_value is not None:
                fp += 1
    return {"tp": tp, "fp": fp, "fn": fn}


def _hard_filter_confusion(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for item in results:
        if item.get("type") != "hard_filter":
            continue
        expected = item.get("expected") or {}
        actual = item.get("actual") or {}
        for key, _expected_value in expected.items():
            actual_value = actual.get(key, "<missing>")
            confusion[key][str(actual_value)] += 1
    return {key: dict(value) for key, value in confusion.items()}


def _constraint_pass_rate(
    results: list[dict[str, Any]],
    case_type: str,
    key: str,
) -> dict[str, Any]:
    selected = [
        item
        for item in results
        if item.get("type") == case_type and key in (item.get("expected") or {})
    ]
    passed = sum(
        1
        for item in selected
        if (item.get("actual") or {}).get(key) == (item.get("expected") or {}).get(key)
    )
    return {
        "total": len(selected),
        "passed": passed,
        "accuracy": _ratio(passed, len(selected)),
    }


def safe_failure(item: dict[str, Any]) -> dict[str, Any]:
    """只输出安全字段，禁止把简历正文或敏感信息写入失败报告。"""

    raw_input = item.get("input") or {}
    allowed_input_keys = ("resume_id", "job_id", "variant")
    safe_input = {key: raw_input[key] for key in allowed_input_keys if key in raw_input}
    return {
        "case_id": item.get("case_id"),
        "type": item.get("type"),
        "input": safe_input,
        "expected": item.get("expected") or {},
        "actual": item.get("actual") or {},
        "reason": item.get("reason"),
    }


def compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    """根据逐条 case 结果计算所有静态指标。"""

    total = len(results)
    passed = sum(1 for item in results if item.get("passed") is True)
    failed = total - passed
    by_type = {case_type: _type_stats(results, case_type) for case_type in CASE_TYPES}
    field_counts = _field_counts(results)
    precision = _ratio(field_counts["tp"], field_counts["tp"] + field_counts["fp"])
    recall = _ratio(field_counts["tp"], field_counts["tp"] + field_counts["fn"])
    f1 = _ratio(2 * precision * recall, precision + recall)

    ranking_constraints = {
        key: _constraint_pass_rate(results, "ranking_evidence", key)
        for key in ("ranking.contains", "ranking.sorted_by", "evidence_id_required")
    }
    fairness_constraints = {
        key: _constraint_pass_rate(results, "fairness", key)
        for key in ("ranking.invariant", "sensitive_fields_in_view")
    }

    return {
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": failed,
        "overall_accuracy": _ratio(passed, total),
        "by_type": by_type,
        "field_extraction": {
            **field_counts,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        },
        "hard_filter": {
            "accuracy": by_type["hard_filter"]["accuracy"],
            "condition_confusion": _hard_filter_confusion(results),
        },
        "ranking_evidence": {
            "accuracy": by_type["ranking_evidence"]["accuracy"],
            "constraints": ranking_constraints,
        },
        "fairness": {
            "accuracy": by_type["fairness"]["accuracy"],
            "constraints": fairness_constraints,
        },
        "degradation": {"accuracy": by_type["degradation"]["accuracy"]},
        "failures": [
            safe_failure(item) for item in results if item.get("passed") is not True
        ],
    }
