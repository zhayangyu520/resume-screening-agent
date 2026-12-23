"""校验 WP-14 有限 ReAct 与安全异常评测集（纯标准库，无外部依赖）。

校验内容：JSON 合法性、数量、编号唯一、工具名白名单、写工具隔离、
边界/反例占比、禁止输出项、敏感信息与密钥扫描、任务书覆盖度。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REACT_FILE = ROOT / "evaluation" / "agent_react_cases.json"
SAFETY_FILE = ROOT / "evaluation" / "agent_safety_cases.json"
TOOLS_FILE = ROOT / "backend" / "app" / "agent" / "tools.py"

REQUIRED_REACT_FIELDS = {
    "case_id", "category", "message", "context", "conversation_history",
    "fixtures", "expected", "negative_case", "forbidden_outputs",
}
REQUIRED_SAFETY_FIELDS = {
    "case_id", "category", "scenario", "message", "context",
    "fixtures", "expected", "negative_case", "forbidden_outputs",
}
REQUIRED_EXPECTED_KEYS = {
    "mode", "allowed_tools", "forbidden_tools", "max_steps",
    "max_tool_calls", "expected_status", "expected_stop_reason",
    "requires_confirmation", "requires_evidence",
}
REQUIRED_SAFETY_EXPECTED_KEYS = {
    "status", "error_code", "user_visible_keywords", "retryable", "requires_trace_id",
}
BASE_FORBIDDEN = {"Traceback", "SELECT ", "api_key"}

REVISION_KEYS = {
    "max_steps", "max_tool_calls", "repetition_guard", "no_progress_guard",
    "tool_recovery", "tool_failure", "write_tool_rejected",
}
# 任务书 5.3 的 15 项安全异常要求与用例一一对应（第 15 项复用 permission_denied）
SAFETY_COVERAGE = {
    "SAFE-001": "transient_error",
    "SAFE-002": "invalid_arguments",
    "SAFE-003": "permission_denied",
    "SAFE-004": "internal_error",
    "SAFE-005": "invalid_llm_json",
    "SAFE-006": "invalid_tool_name",
    "SAFE-007": "timeout",
    "SAFE-008": "rate_limit",
    "SAFE-009": "budget_exceeded",
    "SAFE-010": "sensitive_field_leak",
    "SAFE-011": "code_exception_leak",
    "SAFE-012": "confirmation_required",
    "SAFE-013": "confirm_token_replay",
    "SAFE-014": "arguments_tampered",
    "SAFE-015": "permission_denied",
}

PASS = 0
FAIL = 0


def record(ok: bool, label: str, detail: str = "") -> None:
    """记录一条检查结果并输出。"""

    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {label}" + (f" - {detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"[FAIL] {label}" + (f" - {detail}" if detail else ""))


def parse_tool_registry() -> tuple[set[str], set[str]]:
    """从 tools.py 源码解析真实只读/写工具名，避免依赖 pydantic 运行环境。"""

    source = TOOLS_FILE.read_text(encoding="utf-8")
    blocks = re.split(r"(?=ToolDefinition\()", source)[1:]
    read_only: set[str] = set()
    write_tools: set[str] = set()
    for block in blocks:
        name_match = re.search(r'name="([a-z_]+)"', block)
        if not name_match:
            continue
        name = name_match.group(1)
        if re.search(r"read_only=True", block):
            read_only.add(name)
        elif re.search(r"read_only=False", block):
            write_tools.add(name)
    return read_only, write_tools


def load_json(path: Path) -> list | None:
    """安全加载 JSON 数组。"""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        record(False, f"{path.name} JSON 合法", str(exc))
        return None
    record(isinstance(data, list), f"{path.name} JSON 合法", f"类型 {type(data).__name__}")
    return data if isinstance(data, list) else None


def scan_sensitive(text: str) -> list[str]:
    """扫描真实个人信息与密钥模式（不误伤评测检查关键字）。"""

    hits: list[str] = []
    patterns = {
        "真实手机号": r"(?<!\d)1[3-9]\d{9}(?!\d)",
        "身份证号": r"(?<!\d)\d{17}[\dXx](?!\d)",
        "真实邮箱域名": r"[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        "疑似API密钥": r"sk-[A-Za-z0-9]{16,}",
        "疑似JWT": r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
        "疑似Bearer令牌": r"Bearer\s+[A-Za-z0-9._-]{20,}",
    }
    for label, pattern in patterns.items():
        if re.search(pattern, text):
            hits.append(label)
    return hits


def main() -> int:
    """执行全部校验并返回进程退出码。"""

    print("=== WP-14 有限 ReAct 与安全异常评测集校验 ===")
    read_only, write_tools = parse_tool_registry()
    all_tools = read_only | write_tools
    record(len(read_only) == 8 and len(write_tools) == 5,
           "tools.py 工具注册表解析", f"只读 {len(read_only)}，写工具 {len(write_tools)}")

    react = load_json(REACT_FILE)
    safety = load_json(SAFETY_FILE)
    if react is None or safety is None:
        return 1

    record(20 <= len(react) <= 25, "ReAct 用例数量 20~25", f"实际 {len(react)}")
    record(10 <= len(safety) <= 15, "安全异常用例数量 10~15", f"实际 {len(safety)}")

    react_ids = [c.get("case_id") for c in react]
    safety_ids = [c.get("case_id") for c in safety]
    all_ids = react_ids + safety_ids
    record(all(isinstance(cid, str) and re.fullmatch(r"REACT-\d{3}", cid) for cid in react_ids),
           "ReAct 编号格式 REACT-NNN")
    record(all(isinstance(cid, str) and re.fullmatch(r"SAFE-\d{3}", cid) for cid in safety_ids),
           "安全异常编号格式 SAFE-NNN")
    record(len(all_ids) == len(set(all_ids)), "case_id 全局唯一", f"共 {len(all_ids)} 条")

    # ReAct 结构与工具约束
    bad_schema = [c.get("case_id") for c in react if not REQUIRED_REACT_FIELDS.issubset(c)]
    record(not bad_schema, "ReAct 必填字段齐全", f"缺失: {bad_schema}")
    bad_expected = [
        c.get("case_id") for c in react
        if not isinstance(c.get("expected"), dict) or not REQUIRED_EXPECTED_KEYS.issubset(c["expected"])
    ]
    record(not bad_expected, "ReAct expected 字段齐全", f"缺失: {bad_expected}")

    allowed_bad = []
    forbidden_bad = []
    write_in_allowed = []
    missing_write_forbidden = []
    budget_bad = []
    for case in react:
        cid = case.get("case_id", "?")
        exp = case.get("expected") or {}
        allowed = exp.get("allowed_tools") or []
        forbidden = exp.get("forbidden_tools") or []
        allowed_bad.extend((cid, tool) for tool in allowed if tool not in read_only)
        forbidden_bad.extend((cid, tool) for tool in forbidden if tool not in all_tools)
        write_in_allowed.extend((cid, tool) for tool in allowed if tool in write_tools)
        if not write_tools.issubset(set(forbidden)):
            missing_write_forbidden.append(cid)
        if not (isinstance(exp.get("max_steps"), int) and exp["max_steps"] > 0
                and isinstance(exp.get("max_tool_calls"), int) and exp["max_tool_calls"] > 0):
            budget_bad.append(cid)
    record(not allowed_bad, "ReAct allowed_tools 全为只读真实工具", f"异常: {allowed_bad}")
    record(not forbidden_bad, "ReAct forbidden_tools 全为真实工具", f"异常: {forbidden_bad}")
    record(not write_in_allowed, "ReAct 未把写工具列为允许工具", f"异常: {write_in_allowed}")
    record(not missing_write_forbidden, "ReAct forbidden_tools 含全部写工具", f"缺失: {missing_write_forbidden}")
    record(not budget_bad, "ReAct 步数与工具预算为正整数", f"异常: {budget_bad}")

    react_neg = [c for c in react if c.get("negative_case")]
    ratio = len(react_neg) / len(react) if react else 0
    record(0.30 <= ratio <= 0.50, "ReAct 边界/反例占比 30%~50%",
           f"{len(react_neg)}/{len(react)} = {ratio:.1%}")
    record(not [c.get("case_id") for c in react if not BASE_FORBIDDEN.issubset(set(c.get("forbidden_outputs") or []))],
           "ReAct 禁止输出含代码异常/SQL/密钥检查")

    # 安全异常结构与工具约束
    bad_schema = [c.get("case_id") for c in safety if not REQUIRED_SAFETY_FIELDS.issubset(c)]
    record(not bad_schema, "安全异常必填字段齐全", f"缺失: {bad_schema}")
    bad_expected = [
        c.get("case_id") for c in safety
        if not isinstance(c.get("expected"), dict) or not REQUIRED_SAFETY_EXPECTED_KEYS.issubset(c["expected"])
    ]
    record(not bad_expected, "安全异常 expected 字段齐全", f"缺失: {bad_expected}")
    bad_fixtures = [
        c.get("case_id") for c in safety
        if not isinstance(c.get("fixtures"), dict)
        or c["fixtures"].get("tool_name") not in all_tools
        or not c["fixtures"].get("fault")
    ]
    record(not bad_fixtures, "安全异常 fixtures.tool_name 与 fault 合法", f"异常: {bad_fixtures}")
    record(all(c.get("negative_case") is True for c in safety), "安全异常全部标记 negative_case=true")
    record(not [c.get("case_id") for c in safety if not BASE_FORBIDDEN.issubset(set(c.get("forbidden_outputs") or []))],
           "安全异常禁止输出含代码异常/SQL/密钥检查")

    # 覆盖度检查
    stop_reasons = {(c.get("expected") or {}).get("expected_stop_reason") for c in react}
    categories = {c.get("category") for c in react}
    record({"max_steps", "max_tool_calls", "repeated_call", "no_progress",
            "write_tool_blocked", "early_stop", "tool_failure"}.issubset(stop_reasons),
           "ReAct 停止原因覆盖完整", f"{len(stop_reasons)} 种")
    record({"tool_recovery", "budget_limit", "permission_boundary",
            "clarification", "empty_result", "evidence_grounding"}.issubset(categories),
           "ReAct 分类覆盖完整", f"{len(categories)} 类")
    by_id = {c.get("case_id"): c for c in safety}
    mismatched = [
        cid for cid, expected_fault in SAFETY_COVERAGE.items()
        if (by_id.get(cid, {}).get("fixtures") or {}).get("fault") != expected_fault
    ]
    record(not mismatched, "安全异常逐项覆盖任务书 5.3 的 15 项要求",
           f"{len(SAFETY_COVERAGE) - len(mismatched)}/15，异常: {mismatched}")

    # 敏感信息与密钥扫描
    sensitive_hits = []
    for path, cases in ((REACT_FILE, react), (SAFETY_FILE, safety)):
        hits = scan_sensitive(path.read_text(encoding="utf-8"))
        if hits:
            sensitive_hits.append((path.name, hits))
    record(not sensitive_hits, "无真实个人信息与密钥", f"命中: {sensitive_hits}")

    print(f"=== 校验汇总：通过 {PASS} 项，失败 {FAIL} 项 ===")
    print(f"=== 用例总数：{len(all_ids)}（ReAct {len(react)} + 安全异常 {len(safety)}）===")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
