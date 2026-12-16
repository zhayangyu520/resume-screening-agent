"""JD 规则编辑接口的请求和响应模型。"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.schemas.contracts import (
    APIModel,
    JobVersionResponse,
    RuleCondition,
    SkillRuleGroup,
)


class JobRulesUpdateRequest(APIModel):
    """编辑已解析 JD 的完整规则配置；保存时会创建新版本。"""

    title: str | None = None
    hard_conditions: list[RuleCondition] = Field(default_factory=list)
    skill_groups: list[SkillRuleGroup] = Field(default_factory=list)
    soft_requirements: list[str] = Field(default_factory=list)
    change_summary: str | None = None


class JobRulesVersionResponse(JobVersionResponse):
    """规则修改生成的新版本，附带机器可读的变更摘要。"""

    change_summary: dict[str, Any]
