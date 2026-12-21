"""LLM 网关测试：客户端缓存、请求超时配置和 usage 提取。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest

from app.core.config import settings
from app.services import llm_gateway as llm_gateway_module
from app.services.llm_gateway import (
    LLMUsage,
    OpenAICompatibleJSONClient,
    clear_default_llm_client_cache,
    get_default_llm_client,
    warm_default_llm_client,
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
def _flaky_openai_client(
    content: str,
    usage: Any,
    exceptions: list[Exception],
) -> tuple[Any, list[int]]:
    calls: list[int] = []

    class Completions:
        def create(self, **kwargs):
            calls.append(1)
            if len(calls) <= len(exceptions):
                raise exceptions[len(calls) - 1]
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                usage=usage,
            )

    return SimpleNamespace(chat=SimpleNamespace(completions=Completions())), calls


def test_transport_timeout_is_retried_once_without_sdk_hidden_retry() -> None:
    """APITimeoutError 应按显式预算重试一次，并保留第二次成功的 usage。"""

    request = httpx.Request("POST", "https://example.invalid")
    timeout_error = openai.APITimeoutError(request=request)
    fake, calls = _flaky_openai_client(
        '{"intent":"search_jobs","confidence":0.9}',
        SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        [timeout_error],
    )
    client = OpenAICompatibleJSONClient(
        base_url="https://example.invalid",
        api_key="test-key",
        model="test-model",
        max_retries=1,
        retry_backoff_seconds=0,
        client=fake,
    )
    content, usage = client.complete_json_with_usage(
        system_prompt="system",
        user_prompt="user",
    )
    assert content == '{"intent":"search_jobs","confidence":0.9}'
    assert usage == LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    assert len(calls) == 2


def test_non_retryable_error_is_not_retried() -> None:
    """非法参数/业务错误不属于传输瞬态，不能自动重试。"""

    fake, calls = _flaky_openai_client(
        '{"ok":true}',
        None,
        [ValueError("bad request")],
    )
    client = OpenAICompatibleJSONClient(
        base_url="https://example.invalid",
        api_key="test-key",
        model="test-model",
        max_retries=1,
        retry_backoff_seconds=0,
        client=fake,
    )
    with pytest.raises(llm_gateway_module.LLMClientError):
        client.complete_json_with_usage(system_prompt="system", user_prompt="user")
    assert len(calls) == 1


def test_usage_estimated_cost_uses_configurable_per_million_rates() -> None:
    """成本公式按输入/输出百万 Token 费率计算，默认费率为 0。"""

    usage = LLMUsage(prompt_tokens=1_000_000, completion_tokens=500_000, total_tokens=1_500_000)
    assert usage.estimated_cost(2.0, 4.0) == 4.0
    assert usage.estimated_cost() == 0.0


def test_warm_default_llm_client_only_builds_in_real_mode(monkeypatch) -> None:
    """启动预热只构造客户端连接池，mock 模式不发请求也不构建客户端。"""

    calls = 0

    def fake_get(config):
        nonlocal calls
        calls += 1
        return object()

    monkeypatch.setattr(llm_gateway_module, "get_default_llm_client", fake_get)
    monkeypatch.setattr(settings, "llm_mode", "real")
    assert warm_default_llm_client(settings) is not None
    assert calls == 1

    monkeypatch.setattr(settings, "llm_mode", "mock")
    assert warm_default_llm_client(settings) is None
    assert calls == 1

def test_default_llm_client_accepts_router_budget_overrides(monkeypatch) -> None:
    """同一缓存工厂可按覆盖参数构建路由专用客户端预算。"""

    clear_default_llm_client_cache()
    monkeypatch.setattr(settings, "llm_mode", "real")
    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")
    try:
        client = get_default_llm_client(
            settings,
            timeout_seconds=5.0,
            max_retries=1,
            retry_backoff_seconds=0.3,
        )
        assert client is not None
        assert client.timeout_seconds == 5.0
        assert client.max_retries == 1
        assert client.retry_backoff_seconds == 0.3
    finally:
        clear_default_llm_client_cache()
