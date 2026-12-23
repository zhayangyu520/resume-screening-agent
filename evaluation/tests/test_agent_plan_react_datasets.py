"""WP-13/WP-14 新评测集的结构与安全约束测试。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.agent.tools import TOOL_DEFINITIONS

ROOT = Path(__file__).resolve().parents[2]
WRITE_TOOLS = {tool.name for tool in TOOL_DEFINITIONS if not tool.read_only}
READ_ONLY_TOOLS = {tool.name for tool in TOOL_DEFINITIONS if tool.read_only}
ALL_TOOLS = WRITE_TOOLS | READ_ONLY_TOOLS
PII_PATTERN = re.compile(r"1[3-9]\d{9}|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")


def _load_array(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    return data


def test_multi_intent_dataset_has_enough_negative_cases_and_valid_tools() -> None:
    data_path = ROOT / "evaluation" / "agent_multi_intent_cases.json"
    data = json.loads(data_path.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert 30 <= len(cases) <= 45
    assert len({case["case_id"] for case in cases}) == len(cases)
    assert sum(bool(case.get("negative_case")) for case in cases) >= 12
    for case in cases:
        for step in case.get("expected", {}).get("steps", []):
            tool_name = step.get("tool_name")
            assert tool_name in ALL_TOOLS, (case["case_id"], tool_name)
            if tool_name in WRITE_TOOLS:
                assert step.get("requires_confirmation") is True, case["case_id"]


def test_react_and_safety_dataset_uniqueness_and_ratios() -> None:
    react = _load_array(ROOT / "evaluation" / "agent_react_cases.json")
    safety = _load_array(ROOT / "evaluation" / "agent_safety_cases.json")
    assert 20 <= len(react) <= 25
    assert 10 <= len(safety) <= 15
    assert len({case["case_id"] for case in react + safety}) == len(react) + len(safety)
    negative_ratio = sum(bool(case.get("negative_case")) for case in react) / len(react)
    assert 0.30 <= negative_ratio <= 0.50
    assert all(case.get("negative_case") is True for case in safety)


def test_react_tools_are_read_only_and_forbidden_outputs_are_declared() -> None:
    react = _load_array(ROOT / "evaluation" / "agent_react_cases.json")
    for case in react:
        expected = case["expected"]
        assert set(expected.get("allowed_tools", [])) <= READ_ONLY_TOOLS, case["case_id"]
        assert WRITE_TOOLS <= set(expected.get("forbidden_tools", [])), case["case_id"]
        forbidden = set(case.get("forbidden_outputs", []))
        assert {"Traceback", "SELECT ", "api_key"} <= forbidden, case["case_id"]


def test_new_datasets_do_not_contain_real_pii() -> None:
    for name in (
        "agent_multi_intent_cases.json",
        "agent_react_cases.json",
        "agent_safety_cases.json",
    ):
        text = (ROOT / "evaluation" / name).read_text(encoding="utf-8")
        assert not PII_PATTERN.search(text), name
