"""统一 LLM JSON 网关：兼容 DeepSeek/OpenAI 接口、usage 统计、重试和结构化输出修复。

职责：封装 OpenAI-compatible 客户端、超时/重试、JSON 解析、Schema 校验、
Prompt 修复轮和客户端缓存；mock 模式不创建真实客户端。
上游调用方：intent_router、react_loop、extraction/JD 服务和评测脚本。
下游依赖：openai SDK、Pydantic、settings、request_context 和日志。
"""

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

from app.agent.prompts.registry import PromptSpec, prompt_metadata
from app.core.config import Settings, settings
from app.core.request_context import get_trace_id

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class LLMUsage:
    """单次模型调用的 Token 用量。

    职责：记录 prompt/completion/total tokens，并提供按百万 Token 费率估算成本的方法。
    上游调用方：_read_usage、_UsageCapturingClient 和审计/评测。
    下游依赖：无，纯数据对象。
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def estimated_cost(
        self,
        input_cost_per_million_tokens: float = 0.0,
        output_cost_per_million_tokens: float = 0.0,
    ) -> float:
        """按配置费率估算模型调用成本。

        参数：- input_cost_per_million_tokens：每百万输入 token 费率；
        - output_cost_per_million_tokens：每百万输出 token 费率。
        返回：float：保留 8 位小数的估算成本。
        【被谁调用】：评测/审计统计。 【调用了谁】：数值计算和 round。
        """

        input_cost = max(0.0, float(input_cost_per_million_tokens))
        output_cost = max(0.0, float(output_cost_per_million_tokens))
        return round(
            (self.prompt_tokens / 1_000_000) * input_cost
            + (self.completion_tokens / 1_000_000) * output_cost,
            8,
        )


def _read_usage(response: Any) -> LLMUsage | None:
    """从 OpenAI 响应读取 usage，兼容对象和字典两种结构。

    参数：- response：SDK 响应对象。
    返回：LLMUsage | None：缺失 usage 时返回 None。
    【被谁调用】：OpenAICompatibleJSONClient。 【调用了谁】：getattr、内部 value。
    """

    raw = getattr(response, "usage", None)
    if raw is None:
        return None

    def value(name: str) -> int:
        """读取响应 usage 中的单个非负整数字段。

        参数：- name：字段名。
        返回：int：字段值，非法/缺失按 0。
        【被谁调用】：_read_usage。 【调用了谁】：dict.get/getattr、int、max。
        """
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
    """模型网络调用或响应为空等基础设施错误。
    职责：作为客户端异常的基类，供上层进行有限重试或降级。
    上游调用方：OpenAICompatibleJSONClient、validate/generate 调用。下游依赖：RuntimeError。
    """


class LLMConfigurationError(LLMClientError):
    """真实 LLM 模式缺少必要配置时的错误。
    职责：区分配置错误与网络错误，避免把配置问题误判为可重试瞬态故障。
    上游调用方：get_default_llm_client。下游依赖：LLMClientError。
    """


class LLMClient(Protocol):
    """最小模型调用协议，便于测试注入假客户端。

    职责：只暴露 complete_json 方法，隐藏具体 SDK。
    上游调用方：intent_router、react_loop、extraction/JD 服务。下游依赖：typing.Protocol。
    """

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
        """返回模型原始文本响应，调用方负责解析和校验 JSON。

        参数：- system_prompt：系统提示；- user_prompt：用户输入。
        返回：str：模型原始文本。
        【被谁调用】：generate_validated_json。 【调用了谁】：实现类或测试替身。
        """


@dataclass(frozen=True)
class StructuredOutputResult(Generic[T]):
    """带修复次数和原始响应的结构化模型结果。

    职责：保存校验后的 value、最后一次 raw_response 和 repair_attempts。
    上游调用方：generate_validated_json。下游依赖：Generic[T]。
    """

    value: T
    raw_response: str
    repair_attempts: int


class StructuredOutputError(LLMClientError):
    """多次修复后模型输出仍无法通过 Schema 或业务校验。

    职责：保存所有校验错误和最后原始响应，供上层降级和日志记录。
    上游调用方：generate_validated_json 抛出；调用方捕获。下游依赖：LLMClientError。
    """

    def __init__(self, errors: list[str], last_raw_response: str | None = None) -> None:
        """创建结构化输出错误实例。

        参数：- errors：历次错误消息列表；- last_raw_response：最后一次模型原始响应。
        返回：None。
        【被谁调用】：generate_validated_json。 【调用了谁】：Exception.__init__。
        """
        super().__init__("模型结构化输出校验失败")
        self.errors = errors
        self.last_raw_response = last_raw_response


def _is_retryable_transport_exception(exc: Exception) -> bool:
    """判断异常是否属于可重试的传输/瞬时故障。

    参数：- exc：底层异常对象。
    返回：bool：网络、超时、429、5xx 或空响应返回 True。
    【被谁调用】：complete_json_with_usage。 【调用了谁】：isinstance、status_code 判断。
    """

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
    """DeepSeek/OpenAI 兼容的 Chat Completions JSON 客户端。

    职责：构造 SDK 客户端、显式请求 JSON 输出、按策略重试传输错误、返回文本和 usage。
    上游调用方：get_default_llm_client、LLM 路由和抽取服务。下游依赖：OpenAI SDK、LLMUsage、
    settings。
    """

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
        """初始化模型客户端和重试预算。

        参数：- base_url/api_key/model：连接和模型配置；
        - timeout_seconds/max_retries/retry_backoff_seconds：超时与重试策略；- client：
        可选注入替身。
        返回：None。
        【被谁调用】：_get_cached_default_llm_client。 【调用了谁】：OpenAI 构造器。
        """
        self.timeout_seconds = float(timeout_seconds)
        self.model = model
        self.max_retries = max(0, min(3, int(max_retries)))
        self.retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))
        # SDK 自带重试被设为 0，统一交给本网关按状态码和退避策略决定，避免重复重试。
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
        """调用 JSON 模式模型并在可重试传输错误时重试。

        参数：- system_prompt：系统提示；- user_prompt：用户输入。
        返回：tuple[str, LLMUsage | None]：原始回复和 usage。
        【被谁调用】：intent_router usage 包装器。 【调用了谁】：
        self._client.chat.completions.create、time.sleep、_is_retryable_transport_exception。
        """

        attempts = self.max_retries + 1
        last_error: Exception | None = None
        # 只对网络/超时/429/5xx/空响应重试；认证、权限和参数错误立即失败。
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
                    # 重试之间显式退避，避免限流或下游抖动时形成瞬时重试风暴。
                    if self.retry_backoff_seconds > 0:
                        time.sleep(self.retry_backoff_seconds * (attempt + 1))
                    continue
                if isinstance(exc, LLMClientError):
                    raise
                raise LLMClientError(f"模型请求失败：{type(exc).__name__}") from exc
        error_name = type(last_error).__name__ if last_error is not None else "unknown"
        raise LLMClientError(f"模型请求重试耗尽：{error_name}")

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
        """兼容最小 LLMClient 协议，只返回原始文本。

        参数：- system_prompt/user_prompt：提示词。
        返回：str：模型回复。
        【被谁调用】：generate_validated_json。 【调用了谁】：complete_json_with_usage。
        """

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
    """按连接参数缓存默认 LLM 客户端，避免重复创建连接池。

    参数：- base_url/api_key/model；- timeout_seconds/max_retries/retry_backoff_seconds。
    返回：OpenAICompatibleJSONClient。
    【被谁调用】：get_default_llm_client。 【调用了谁】：lru_cache、OpenAICompatibleJSONClient。
    """
    return OpenAICompatibleJSONClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        retry_backoff_seconds=retry_backoff_seconds,
    )


def clear_default_llm_client_cache() -> None:
    """清空默认客户端缓存，供测试或配置热切换使用。

    参数：无。返回：None。
    【被谁调用】：测试和配置切换流程。 【调用了谁】：cache_clear。
    """

    _get_cached_default_llm_client.cache_clear()


def get_default_llm_client(
    config: Settings | None = None,
    *,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
    retry_backoff_seconds: float | None = None,
) -> LLMClient | None:
    """按配置获取复用客户端；允许为路由覆盖超时/重试预算。

    参数：- config：可选 Settings；- timeout_seconds/max_retries/retry_backoff_seconds：可选覆盖。
    返回：LLMClient | None：mock 模式返回 None，缺少 key 抛配置错误。
    【被谁调用】：intent_router、react_loop、抽取/解析服务。 【调用了谁】：settings、
    _get_cached_default_llm_client。
    """

    active = config or settings
    # mock 模式完全禁用真实客户端，本地演示和测试不会触发付费网络请求。
    if active.llm_mode == "mock":
        return None
    # real 模式缺少 API key 属于配置错误，不能当成可重试网络故障。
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
    """启动阶段预热真实客户端连接池，不发送付费模型请求。

    参数：- config：可选 Settings。返回：LLMClient | None。
    【被谁调用】：应用启动流程。 【调用了谁】：get_default_llm_client、日志。
    """

    active = config or settings
    if active.llm_mode != "real":
        return None
    try:
        return get_default_llm_client(active)
    except LLMClientError as exc:
        logger.warning("LLM 路由客户端预热失败: %s", type(exc).__name__)
        return None


def parse_json_object(raw: str) -> dict[str, Any]:
    """解析模型 JSON，兼容 ```json 代码块和前后空白。

    参数：- raw：模型原始文本。返回：dict[str, Any]。
    【被谁调用】：generate_validated_json。 【调用了谁】：json.loads、字符串清理。
    """

    text = raw.strip()
    # 兼容模型常见的 ```json / ``` 包裹和代码块尾部，减少无意义格式修复。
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
    system_prompt: str | PromptSpec,
    user_prompt: str,
    validator: Callable[[dict[str, Any]], T],
    max_repairs: int = 2,
) -> StructuredOutputResult[T]:
    """调用模型并在 JSON/Schema/业务校验失败时最多修复两次。

    参数：- client：LLMClient；- system_prompt/user_prompt：提示词；- validator：dict 校验函数；
    - max_repairs：最大修复轮数。
    返回：StructuredOutputResult[T]。
    【被谁调用】：Agent 路由、ReAct、抽取和 JD 解析服务。 【调用了谁】：client.complete_json、
    parse_json_object、validator、StructuredOutputError。
    """

    errors: list[str] = []
    last_raw: str | None = None
    # 只记录实际选中的版本，不记录模板正文、用户输入或候选人信息。
    metadata = None
    if isinstance(system_prompt, PromptSpec):
        metadata = prompt_metadata(system_prompt)
        system_prompt = system_prompt.system_prompt
    prompt = user_prompt
    for attempt in range(max_repairs + 1):
        try:
            if metadata is not None:
                logger.info(
                    "prompt_call %s",
                    json.dumps({**metadata, "trace_id": get_trace_id(), "attempt": attempt + 1}),
                )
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
            # 修复轮把上一次原始输出和校验错误回传，要求模型只返回完整修正 JSON。
            prompt = (
                f"{user_prompt}\n\n"
                f"上一次输出未通过校验，错误：{message}。\n"
                "请只返回修正后的完整 JSON 对象，不要解释。\n"
                f"上一次输出：{previous}"
            )
    raise StructuredOutputError(errors=errors, last_raw_response=last_raw)
