"""Prompt 注册表与版本追溯测试。"""

from __future__ import annotations

import pytest

from app.agent.graph import classify_intent
from app.agent.prompts.catalog import register_default_prompts
from app.agent.prompts.registry import (
    PromptNotFoundError,
    PromptSpec,
    get_active_prompt,
    get_prompt,
    list_prompts,
    prompt_hash,
    prompt_metadata,
    register_prompt,
)


def test_default_prompts_are_registered_with_expected_versions() -> None:
    register_default_prompts()
    prompts = {spec.prompt_id: spec for spec in list_prompts()}
    assert prompts["resume_extraction"].version == "resume-extract-v1"
    assert prompts["jd_parse"].version == "jd-parse-v1"
    assert prompts["agent_router"].version == "agent-router-v1"
    assert prompts["agent_planner"].version == "agent-planner-v1"
    assert prompts["agent_react"].version == "agent-react-v1"
    assert prompts["agent_answer"].version == "agent-answer-v1"


def test_prompt_metadata_contains_hash_and_schema_version() -> None:
    register_default_prompts()
    spec = get_prompt("agent_router", "agent-router-v1")
    metadata = prompt_metadata(spec)
    assert metadata["prompt_id"] == "agent_router"
    assert metadata["prompt_version"] == "agent-router-v1"
    assert metadata["output_schema_version"] == "agent-intent-v1"
    assert len(metadata["prompt_hash"]) == 64
    assert prompt_hash(spec) == metadata["prompt_hash"]


def test_prompt_registry_rejects_unknown_prompt_and_version() -> None:
    register_default_prompts()
    with pytest.raises(PromptNotFoundError):
        get_prompt("missing_prompt")
    with pytest.raises(PromptNotFoundError):
        get_prompt("agent_router", "agent-router-v999")


def test_prompt_registry_rejects_same_version_with_different_content() -> None:
    register_default_prompts()
    with pytest.raises(ValueError):
        register_prompt(
            PromptSpec(
                prompt_id="agent_router",
                version="agent-router-v1",
                task_type="routing",
                system_prompt="different prompt",
                output_schema_version="agent-intent-v1",
                description="conflict",
            )
        )


def test_intent_router_exposes_prompt_version_in_classification_result() -> None:
    result = classify_intent({"message": "搜索 Java 岗位", "step_count": 0})
    assert result["routing_prompt_version"] == "agent-router-v1"

def test_active_prompt_uses_configured_version_and_falls_back_to_latest() -> None:
    register_prompt(
        PromptSpec(
            prompt_id="test_prompt",
            version="test-v1",
            task_type="test",
            system_prompt="v1",
            output_schema_version="v1",
            description="test",
        )
    )
    register_prompt(
        PromptSpec(
            prompt_id="test_prompt",
            version="test-v2",
            task_type="test",
            system_prompt="v2",
            output_schema_version="v2",
            description="test",
        )
    )
    assert get_active_prompt("test_prompt", "test-v1").version == "test-v1"
    assert get_active_prompt("test_prompt", "missing-version").version == "test-v2"


def test_router_reports_configured_prompt_version(monkeypatch) -> None:
    from app.core.config import settings

    register_prompt(
        PromptSpec(
            prompt_id="agent_router",
            version="agent-router-v2",
            task_type="routing",
            system_prompt="router v2",
            output_schema_version="agent-intent-v1",
            description="test router v2",
        )
    )
    monkeypatch.setattr(settings, "agent_router_prompt_version", "agent-router-v2")
    result = classify_intent({"message": "搜索 Java 岗位", "step_count": 0})
    assert result["routing_prompt_version"] == "agent-router-v2"
