"""Prompt 注册表：把 System Prompt 当作可版本化、可追溯的代码资产管理。

职责：
- 注册 Prompt 版本并拒绝同键不同内容覆盖；
- 按指定版本或最近启用版本读取 Prompt；
- 提供稳定哈希和脱敏元数据用于日志/审计；
- 配置版本不存在时回退最新启用版本，支持发布容错和回滚。

上游调用方：服务层抽取、JD 解析、Agent 路由/Planner/ReAct/Answer。
下游依赖：dataclass、hashlib.sha256、catalog 默认 Prompt 注册。
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256


class PromptNotFoundError(LookupError):
    """请求的 Prompt 或版本不存在/未启用时抛出的异常。

    职责：让调用方区分“没有该 Prompt”与普通运行时错误，供 get_active_prompt 回退。
    上游调用方：get_prompt 抛出；get_active_prompt 捕获。
    下游依赖：无，继承 LookupError。
    """


@dataclass(frozen=True)
class PromptSpec:
    """一个可版本化的 Prompt 定义。

    职责：保存 prompt_id、version、任务类型、System Prompt、输出 schema 版本、描述和启用状态；
    不可变对象保证注册后不会被业务代码意外修改。
    上游调用方：catalog.py 内置 Prompt 定义和注册表。
    下游依赖：无，纯数据对象。
    """

    prompt_id: str
    version: str
    task_type: str
    system_prompt: str
    output_schema_version: str
    description: str
    enabled: bool = True


# 注册表是进程内不可变 Prompt 资产目录，键为 (prompt_id, version)。
_PROMPTS: dict[tuple[str, str], PromptSpec] = {}


def register_prompt(spec: PromptSpec) -> PromptSpec:
    """注册一个 Prompt 版本，并保证同键内容不可变。

    参数：
    - spec：PromptSpec 定义。

    返回：
    - PromptSpec：已注册的同一对象。

    【被谁调用】：prompts.catalog.register_default_prompts。
    【调用了谁】：_PROMPTS、ValueError。
    """

    key = (spec.prompt_id, spec.version)
    existing = _PROMPTS.get(key)
    # 同键同内容允许幂等注册；同键不同内容必须拒绝，避免运行时悄悄改变 Prompt 行为。
    if existing is not None:
        if existing == spec:
            return existing
        raise ValueError(f"Prompt 版本已注册且内容不同：{spec.prompt_id}:{spec.version}")
    _PROMPTS[key] = spec
    return spec


def get_prompt(prompt_id: str, version: str | None = None) -> PromptSpec:
    """读取指定 Prompt 版本或最近启用的版本。

    参数：
    - prompt_id：Prompt 业务标识；
    - version：可选版本号，None 时取最近注册的启用版本。

    返回：
    - PromptSpec：找到的 Prompt 定义。

    【被谁调用】：get_active_prompt、测试和运维查看。
    【调用了谁】：_PROMPTS、PromptNotFoundError。
    """

    if version is not None:
        spec = _PROMPTS.get((prompt_id, version))
        if spec is None or not spec.enabled:
            raise PromptNotFoundError(f"Prompt 不存在或未启用：{prompt_id}:{version}")
        return spec
    # 未指定版本时按注册顺序取最后一个启用版本，作为“最新版本”的约定。
    candidates = [
        spec for (item_id, _), spec in _PROMPTS.items() if item_id == prompt_id and spec.enabled
    ]
    if not candidates:
        raise PromptNotFoundError(f"Prompt 不存在或未启用：{prompt_id}")
    return candidates[-1]


def list_prompts() -> list[PromptSpec]:
    """按注册顺序返回全部 Prompt 元数据。

    参数：无。
    返回：list[PromptSpec]：当前进程注册表快照。

    【被谁调用】：调试、管理接口和测试。
    【调用了谁】：_PROMPTS.values。
    """

    return list(_PROMPTS.values())


def prompt_hash(spec: PromptSpec) -> str:
    """计算 System Prompt 的稳定 SHA256。

    参数：
    - spec：PromptSpec。

    返回：
    - str：64 位十六进制哈希，用于审计和评测追溯。

    【被谁调用】：prompt_metadata、测试。
    【调用了谁】：hashlib.sha256、encode。
    """

    # 只对 System Prompt 原文做哈希，日志/审计可保存哈希但不保存 Prompt 敏感正文。
    return sha256(spec.system_prompt.encode("utf-8")).hexdigest()


def prompt_metadata(spec: PromptSpec) -> dict[str, str]:
    """生成可写入日志/审计的脱敏 Prompt 元数据。

    参数：
    - spec：PromptSpec。

    返回：
    - dict[str, str]：prompt_id、version、hash 和输出 schema 版本。

    【被谁调用】：业务模型调用和审计记录。
    【调用了谁】：prompt_hash。
    """

    return {
        "prompt_id": spec.prompt_id,
        "prompt_version": spec.version,
        "prompt_hash": prompt_hash(spec),
        "output_schema_version": spec.output_schema_version,
    }


def get_active_prompt(prompt_id: str, configured_version: str | None = None) -> PromptSpec:
    """按配置读取 Prompt；配置版本缺失时回退最新启用版本。

    参数：
    - prompt_id：Prompt 标识；
    - configured_version：配置选中的版本，可为 None。

    返回：
    - PromptSpec：指定版本或最新启用版本。

    【被谁调用】：resume/JD 抽取、Agent 路由、Planner、ReAct、Answer。
    【调用了谁】：register_default_prompts、get_prompt、PromptNotFoundError。
    """

    from app.agent.prompts.catalog import register_default_prompts

    register_default_prompts()
    # 配置版本找不到或未启用时回退最新版本，避免发布配置错误导致整个业务不可用。
    if configured_version:
        try:
            return get_prompt(prompt_id, configured_version)
        except PromptNotFoundError:
            return get_prompt(prompt_id)
    return get_prompt(prompt_id)
