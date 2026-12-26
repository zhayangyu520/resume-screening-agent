"""JD 规则编辑接口的请求与响应数据契约。

职责：
- JobRulesUpdateRequest 约束规则编辑请求的可选字段；
- JobRulesVersionResponse 在新版本响应上附加机器可读变更摘要；
- 让路由、服务层和前端使用同一套字段命名。

上游调用方：app.api.v1.routes.jobs 和 app.services.jobs.create_rule_version。
下游依赖：APIModel、JobVersionResponse、RuleCondition、SkillRuleGroup。
"""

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
    """编辑 JD 规则时提交的完整规则配置，保存会生成新版本。

    职责：接收标题、硬性条件、技能组、软要求和可读变更说明；
    未提交的字段使用空列表或 None 进入服务层，不直接修改旧版本。
    上游调用方：jobs 路由的 update_job_rules_record。
    下游依赖：APIModel、RuleCondition、SkillRuleGroup 和 Pydantic 校验。
    """

    # 规则编辑允许覆盖岗位标题；None 表示沿用源版本标题，不把空值误当成清空。
    title: str | None = None
    # 硬性条件、技能组和软要求是评分规则的结构化输入，空列表代表该维度无规则。
    hard_conditions: list[RuleCondition] = Field(default_factory=list)
    skill_groups: list[SkillRuleGroup] = Field(default_factory=list)
    soft_requirements: list[str] = Field(default_factory=list)
    change_summary: str | None = None


class JobRulesVersionResponse(JobVersionResponse):
    """规则修改生成的新版本响应，附带机器可读的变更摘要。

    职责：在标准 JD 版本响应之外返回 change_summary，供前端展示改了什么；
    变更摘要只描述规则差异，不改变历史版本的解析内容。
    上游调用方：jobs 路由的 update_job_rules_record。
    下游依赖：JobVersionResponse 与 APIModel。
    """

    # change_summary 由 diff_parsed_jd 生成，可能包含新增、删除和修改的规则项。
    change_summary: dict[str, Any]
