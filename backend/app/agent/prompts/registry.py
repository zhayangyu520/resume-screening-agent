"""Prompt 注册表：把 Prompt 当作可版本化、可追溯的代码资产。"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256


class PromptNotFoundError(LookupError):
    """请求的 Prompt 或版本不存在。"""


@dataclass(frozen=True)
class PromptSpec:
    """一个可版本化的 Prompt 定义。"""

    prompt_id: str
    version: str
    task_type: str
    system_prompt: str
    output_schema_version: str
    description: str
    enabled: bool = True


_PROMPTS: dict[tuple[str, str], PromptSpec] = {}


def register_prompt(spec: PromptSpec) -> PromptSpec:
    """注册 Prompt；相同键和相同内容幂等，相同键不同内容拒绝覆盖。"""

    key = (spec.prompt_id, spec.version)
    existing = _PROMPTS.get(key)
    if existing is not None:
        if existing == spec:
            return existing
        raise ValueError(f"Prompt 版本已注册且内容不同：{spec.prompt_id}:{spec.version}")
    _PROMPTS[key] = spec
    return spec


def get_prompt(prompt_id: str, version: str | None = None) -> PromptSpec:
    """获取指定 Prompt；未指定版本时返回该 Prompt 最近注册的启用版本。"""

    if version is not None:
        spec = _PROMPTS.get((prompt_id, version))
        if spec is None or not spec.enabled:
            raise PromptNotFoundError(f"Prompt 不存在或未启用：{prompt_id}:{version}")
        return spec
    candidates = [
        spec for (item_id, _), spec in _PROMPTS.items() if item_id == prompt_id and spec.enabled
    ]
    if not candidates:
        raise PromptNotFoundError(f"Prompt 不存在或未启用：{prompt_id}")
    return candidates[-1]


def list_prompts() -> list[PromptSpec]:
    """按注册顺序返回全部 Prompt 元数据。"""

    return list(_PROMPTS.values())


def prompt_hash(spec: PromptSpec) -> str:
    """返回 System Prompt 的稳定哈希，用于审计和评测追溯。"""

    return sha256(spec.system_prompt.encode("utf-8")).hexdigest()


def prompt_metadata(spec: PromptSpec) -> dict[str, str]:
    """返回可写入日志/审计的脱敏 Prompt 元数据，不包含 Prompt 原文。"""

    return {
        "prompt_id": spec.prompt_id,
        "prompt_version": spec.version,
        "prompt_hash": prompt_hash(spec),
        "output_schema_version": spec.output_schema_version,
    }


def get_active_prompt(prompt_id: str, configured_version: str | None = None) -> PromptSpec:
    """按配置读取 Prompt 版本；配置版本不存在时回退当前最新版本，便于回滚和容错。"""

    from app.agent.prompts.catalog import register_default_prompts

    register_default_prompts()
    if configured_version:
        try:
            return get_prompt(prompt_id, configured_version)
        except PromptNotFoundError:
            return get_prompt(prompt_id)
    return get_prompt(prompt_id)
