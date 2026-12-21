"""LLM 网关测试：客户端缓存、请求超时配置和 usage 提取。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.core.config import settings
from app.services.llm_gateway import (
    LLMUsage,
    OpenAICompatibleJSONClient,
    clear_default_llm_client_cache,
    get_default_llm_client,
)


def _fake_openai_client(content: str, usage: Any) -> Any:
    class Completions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                usage=usage,
            )

    return SimpleNamespace(chat=SimpleNamespace(completions=Completions()))


def test_openai_client_returns_content_and_usage() -> None:
    """JSON 客户端应同时返回原始文本和标准化 Token Usage。"""

    fake = _fake_openai_client(
        '{"intent":"search_jobs","confidence":0.9}',
        SimpleNamespace(prompt_tokens=11, completion_tokens=7, total_tokens=18),
    )
    client = OpenAICompatibleJSONClient(
        base_url="https://example.invalid",
        api_key="test-key",
        model="test-model",
        client=fake,
    )
    content, usage = client.complete_json_with_usage(
        system_prompt="system",
        user_prompt="user",
    )
    assert content == '{"intent":"search_jobs","confidence":0.9}'
    assert usage == LLMUsage(prompt_tokens=11, completion_tokens=7, total_tokens=18)
    assert client.complete_json(system_prompt="system", user_prompt="user") == content


def test_default_llm_client_is_cached(monkeypatch) -> None:
    """相同配置下应复用同一个 OpenAI 客户端，避免每次请求重新建连接池。"""

    clear_default_llm_client_cache()
    monkeypatch.setattr(settings, "llm_mode", "real")
    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")
    monkeypatch.setattr(settings, "llm_request_timeout_seconds", 9.0)
    try:
        first = get_default_llm_client(settings)
        second = get_default_llm_client(settings)
        assert first is not None
        assert first is second
    finally:
        clear_default_llm_client_cache()