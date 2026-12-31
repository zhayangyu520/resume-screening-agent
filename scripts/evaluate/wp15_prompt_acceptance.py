"""WP-15 离线核对。仅在含合成业务数据的隔离验收库中以独立进程运行。"""

import json
import logging
from dataclasses import replace
from hashlib import sha256
from unittest.mock import patch

from app.agent import intent_router, react_loop
from app.agent.graph import agent_graph
from app.agent.prompts.registry import get_active_prompt, get_prompt, register_prompt
from app.core.config import settings
from app.core.request_context import set_trace_id
from app.db.session import SessionLocal
from app.models.audit import AuditEvent
from app.models.resume import ResumeVersion
from app.models.screening import ScreeningResult, ScreeningTask
from app.models.user import User
from app.schemas.agent_plan import PlanStatus
from app.services import llm_gateway
from sqlalchemy import select


def snapshot():
    """每次使用独立连接按主键读取全部列，只向报告输出行数。"""
    tables = (ScreeningTask, ScreeningResult, ResumeVersion, AuditEvent)
    with SessionLocal() as db:
        rows = {
            t.__tablename__: db.execute(select(t.__table__).order_by(t.id)).all()
            for t in tables
        }
    assert all(rows.values()), "缺少历史样本"
    return rows


class Recorder(logging.Handler):
    def __init__(self):
        super().__init__()
        self.calls = []

    def emit(self, record):
        if record.msg == "prompt_call %s":
            self.calls.append(json.loads(record.args[0]))


class OfflineClient:
    """独立保存实际发送的模板指纹，避免仅比较注册表自身。"""

    def __init__(self):
        self.sent = []
        self.reply = {}

    def complete_json(self, *, system_prompt, user_prompt):
        self.sent.append(sha256(system_prompt.encode()).hexdigest())
        return json.dumps(self.reply)


def run():
    before = snapshot()
    v1 = get_active_prompt("agent_router", "agent-router-v1")
    v2 = replace(v1, version="agent-router-v2", system_prompt=v1.system_prompt + "\n仅返回 JSON。")
    register_prompt(v2)
    client = OfflineClient()
    log = Recorder()
    logger = llm_gateway.logger
    logger.setLevel(logging.INFO)
    logger.addHandler(log)
    task = before["screening_tasks"][0].task_code
    message = f"{task} 处理好了吗"
    with (
        patch.object(intent_router, "get_default_llm_client", return_value=client),
        patch.object(react_loop, "get_default_llm_client", return_value=client),
        patch.object(settings, "llm_mode", "real"),
        patch.object(settings, "agent_llm_routing_enabled", True),
        patch.object(settings, "agent_semantic_routing_enabled", False),
        patch.object(settings, "agent_router_prompt_version", v1.version),
    ):
        route = intent_router.build_default_llm_router()
        client.reply = {"intent": "get_task_status", "confidence": 0.99}
        for spec in (v1, v2):
            settings.agent_router_prompt_version = spec.version
            set_trace_id("PV02-" + spec.version)
            with SessionLocal() as db:
                user = db.scalars(select(User).where(User.username == "recruiter")).one()
                result = agent_graph.invoke({
                    "message": message, "context": {}, "llm_router": route, "db": db, "user": user,
                })
                assert result["tool_name"] == "get_task_status"
                assert result["tool_result"]["success"] and task in result["answer"]
                assert result["routing_prompt_version"] == spec.version
            assert log.calls[-1]["prompt_version"] == spec.version
            assert snapshot() == before
        assert client.sent[0] != client.sent[1]

        # 生产规划器按规则编排。这里单独将已注册的规划模板送入真实 JSON 网关。
        set_trace_id("PV01-planner")
        client.reply = {"mode": "plan", "steps": [], "needs_clarification": True, "confidence": 0.5}
        plan = llm_gateway.generate_validated_json(
            client,
            system_prompt=get_active_prompt("agent_planner", settings.agent_planner_prompt_version),
            user_prompt=json.dumps({"message": message, "allowed_tools": ["get_task_status"]}),
            validator=lambda data: data["steps"],
        )
        assert plan.value == []
        set_trace_id("PV01-react")
        client.reply = {"action": "finish", "finish_reason": "sufficient"}
        decide = react_loop._make_llm_decider()
        assert decide(message, {}, [], remaining_steps=2, remaining_tool_calls=1).finish_reason == (
            "sufficient"
        )
        set_trace_id("PV01-answer")
        client.reply = {"answer": "已完成", "status": "completed"}
        answer = react_loop._compose_answer(
            message, [react_loop.ReactObservation("s1", "get_task_status", True, "已完成")],
            stop_reason="sufficient", plan_status=PlanStatus.COMPLETED,
        )
        assert answer.answer == "已完成"
    logger.removeHandler(log)
    assert [row["prompt_id"] for row in log.calls] == [
        "agent_router", "agent_router", "agent_planner", "agent_react", "agent_answer",
    ]
    for row, sent in zip(log.calls, client.sent, strict=True):
        spec = get_prompt(row["prompt_id"], row["prompt_version"])
        assert row["prompt_hash"] == sent == sha256(spec.system_prompt.encode()).hexdigest()
    assert before == snapshot()
    print(json.dumps({
        "mode": "offline_stub", "planner": "gateway_probe", "calls": log.calls,
        "unchanged_rows": {name: len(rows) for name, rows in before.items()},
    }, indent=2))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请启用断言")
    run()
