"""统一 LLM JSON 网关：支持 DeepSeek/OpenAI 兼容接口、JSON 解析与最多两次修复。"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Generic, Protocol, TypeVar

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.core.request_context import get_trace_id

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class LLMUsage:
    """单次模型调用的 Token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def estimated_cost(
        self,
        input_cost_per_million_tokens: float = 0.0,
        output_cost_per_million_tokens: float = 0.0,
    ) -> float:
        """按可配置的百万 Token 费率计算估算成本；未配置费率时返回 0。"""

        input_cost = max(0.0, float(input_cost_per_million_tokens))
        output_cost = max(0.0, float(output_cost_per_million_tokens))
        return round(
            (self.prompt_tokens / 1_000_000) * input_cost
            + (self.completion_tokens / 1_000_000) * output_cost,
            8,
        )


def _read_usage(response: Any) -> LLMUsage | None:
    """从 OpenAI-compatible 响应提取 usage，兼容对象和字典。"""

    raw = getattr(response, "usage", None)
    if raw is None:
        return None

    def value(name: str) -> int:
        item = raw.get(name, 0) if isinstance(raw, dict) else getattr(raw, name, 0)
        return max(0, int(item or 0))

    prompt_tokens = value("prompt_tokens")
    completion_tokens = value("completion_tokens")
    total_tokens = value("total_tokens") or prompt_tokens + completion_tokens
    return LLMUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
    )


class LLMClientError(RuntimeError):
    """模型网络调用或响应为空等基础设施错误。"""


class LLMConfigurationError(LLMClientError):
    """真实 LLM 模式缺少必要配置。"""


class LLMClient(Protocol):
    """最小模型调用协议，便于测试中注入假客户端。"""

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
        """返回模型原始文本响应；调用方负责解析和校验 JSON。"""


@dataclass(frozen=True)
class StructuredOutputResult(Generic[T]):
    """带修复次数和原始响应的结构化模型结果。"""

    value: T
    raw_response: str
    repair_attempts: int


class StructuredOutputError(LLMClientError):
    """多次修复后模型输出仍无法通过 Schema 或业务校验。"""

    def __init__(self, errors: list[str], last_raw_response: str | None = None) -> None:
        super().__init__("模型结构化输出校验失败")
        self.errors = errors
        self.last_raw_response = last_raw_response


def _is_retryable_transport_exception(exc: Exception) -> bool:
    """只重试网络、限流、5xx 和空响应；参数/权限错误不重试。"""

    if isinstance(
        exc,
        (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError),
    ):
        return True
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and (status_code == 429 or status_code >= 500):
        return True
    if isinstance(exc, LLMClientError) and any(
        token in str(exc) for token in ("空响应", "响应结构不完整")
    ):
        return True
    return False


class OpenAICompatibleJSONClient:
    """DeepSeek/OpenAI 兼容的 Chat Completions JSON 客户端。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 45.0,
        max_retries: int = 1,
        retry_backoff_seconds: float = 0.5,
        client: Any | None = None,
    ) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self.model = model
        self.max_retries = max(0, min(3, int(max_retries)))
        self.retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))
        self._client = client or OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=0,
        )

    def complete_json_with_usage(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[str, LLMUsage | None]:
        """显式调用 JSON 模式，按策略重试传输错误并返回 usage。"""

        attempts = self.max_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0,
                    response_format={"type": "json_object"},
                )
                try:
                    content = response.choices[0].message.content
                except (AttributeError, IndexError, TypeError) as exc:
                    raise LLMClientError("模型响应结构不完整") from exc
                if not isinstance(content, str) or not content.strip():
                    raise LLMClientError("模型返回了空响应")
                return content, _read_usage(response)
            except Exception as exc:
                last_error = exc
                retryable = _is_retryable_transport_exception(exc)
                if retryable and attempt + 1 < attempts:
                    logger.warning(
                        "LLM 传输失败，准备重试 trace_id=%s attempt=%s error=%s",
                        get_trace_id(),
                        attempt + 1,
                        type(exc).__name__,
                    )
                    if self.retry_backoff_seconds > 0:
                        time.sleep(self.retry_backoff_seconds * (attempt + 1))
                    continue
                if isinstance(exc, LLMClientError):
                    raise
                raise LLMClientError(f"模型请求失败：{type(exc).__name__}") from exc
        error_name = type(last_error).__name__ if last_error is not None else "unknown"
        raise LLMClientError(f"模型请求重试耗尽：{error_name}")

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
        """兼容最小 LLMClient 协议，只返回原始文本。"""

        content, _ = self.complete_json_with_usage(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        return content


@lru_cache(maxsize=4)
def _get_cached_default_llm_client(
    base_url: str,
    api_key: str,
    model: str,
    timeout_seconds: float,
    max_retries: int,
    retry_backoff_seconds: float,
) -> OpenAICompatibleJSONClient:
    return OpenAICompatibleJSONClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        retry_backoff_seconds=retry_backoff_seconds,
    )


def clear_default_llm_client_cache() -> None:
    """测试或配置热切换后清空客户端缓存。"""

    _get_cached_default_llm_client.cache_clear()


def get_default_llm_client(
    config: Settings | None = None,
    *,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
    retry_backoff_seconds: float | None = None,
) -> LLMClient | None:
    """按配置返回复用客户端；可选参数用于路由与抽取使用独立预算。"""

    active = config or settings
    if active.llm_mode == "mock":
        return None
    if not active.llm_api_key.strip():
        raise LLMConfigurationError("LLM_MODE=real 时必须配置 LLM_API_KEY")
    resolved_timeout = (
        active.llm_request_timeout_seconds if timeout_seconds is None else timeout_seconds
    )
    resolved_retries = active.llm_max_retries if max_retries is None else max_retries
    resolved_backoff = (
        active.llm_retry_backoff_seconds
        if retry_backoff_seconds is None
        else retry_backoff_seconds
    )
    return _get_cached_default_llm_client(
        active.llm_base_url,
        active.llm_api_key,
        active.llm_model,
        resolved_timeout,
        resolved_retries,
        resolved_backoff,
    )


def warm_default_llm_client(config: Settings | None = None) -> LLMClient | None:
    """在启动阶段预初始化客户端连接池；不发送付费模型请求。"""

    active = config or settings
    if active.llm_mode != "real":
        return None
    try:
        return get_default_llm_client(active)
    except LLMClientError as exc:
        logger.warning("LLM 路由客户端预热失败: %s", type(exc).__name__)
        return None


def parse_json_object(raw: str) -> dict[str, Any]:
    """解析模型 JSON 对象，兼容 ```json 代码块包裹。"""

    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式非法：{exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("模型输出必须是 JSON 对象")
    return data


def generate_validated_json(
    client: LLMClient,
    *,
    system_prompt: str,
    user_prompt: str,
    validator: Callable[[dict[str, Any]], T],
    max_repairs: int = 2,
) -> StructuredOutputResult[T]:
    """调用模型并在 JSON、Schema 或业务校验失败时最多自动修复两次。"""

    errors: list[str] = []
    last_raw: str | None = None
    prompt = user_prompt
    for attempt in range(max_repairs + 1):
        try:
            raw = client.complete_json(system_prompt=system_prompt, user_prompt=prompt)
            last_raw = raw
            data = parse_json_object(raw)
            value = validator(data)
            return StructuredOutputResult(value=value, raw_response=raw, repair_attempts=attempt)
        except (
            LLMClientError,
            json.JSONDecodeError,
            ValidationError,
            ValueError,
            TypeError,
        ) as exc:
            message = str(exc) or type(exc).__name__
            errors.append(message)
            logger.warning(
                "结构化输出校验失败 trace_id=%s attempt=%s error=%s raw_length=%s",
                get_trace_id(),
                attempt + 1,
                message,
                len(last_raw or ""),
            )
            if attempt >= max_repairs:
                break
            previous = (last_raw or "")[:6000]
            prompt = (
                f"{user_prompt}\n\n"
                f"上一次输出未通过校验，错误：{message}。\n"
                "请只返回修正后的完整 JSON 对象，不要解释。\n"
                f"上一次输出：{previous}"
            )
    raise StructuredOutputError(errors=errors, last_raw_response=last_raw)
