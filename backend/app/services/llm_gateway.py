"""统一 LLM JSON 网关：支持 DeepSeek/OpenAI 兼容接口、JSON 解析与最多两次修复。"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Generic, Protocol, TypeVar

from openai import OpenAI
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


class OpenAICompatibleJSONClient:
    """DeepSeek/OpenAI 兼容的 Chat Completions JSON 客户端。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 45.0,
        client: Any | None = None,
    ) -> None:
        self.model = model
        self._client = client or OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
        )

    def complete_json_with_usage(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[str, LLMUsage | None]:
        """调用 JSON 模式并返回文本和 usage，避免共享可变状态造成并发串用。"""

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
        except Exception as exc:
            raise LLMClientError(f"模型请求失败：{type(exc).__name__}") from exc
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, TypeError) as exc:
            raise LLMClientError("模型响应结构不完整") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMClientError("模型返回了空响应")
        return content, _read_usage(response)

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
) -> OpenAICompatibleJSONClient:
    return OpenAICompatibleJSONClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
    )


def clear_default_llm_client_cache() -> None:
    """测试或配置热切换后清空客户端缓存。"""

    _get_cached_default_llm_client.cache_clear()


def get_default_llm_client(config: Settings | None = None) -> LLMClient | None:
    """按配置返回复用的客户端；mock 模式返回 None。"""

    active = config or settings
    if active.llm_mode == "mock":
        return None
    if not active.llm_api_key.strip():
        raise LLMConfigurationError("LLM_MODE=real 时必须配置 LLM_API_KEY")
    return _get_cached_default_llm_client(
        active.llm_base_url,
        active.llm_api_key,
        active.llm_model,
        active.llm_request_timeout_seconds,
    )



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
