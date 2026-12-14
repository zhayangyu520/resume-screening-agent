# WP-04 JD 解析与规则编辑

> 状态：待认领  
> 预计投入：10–14 小时  
> 难度：中  
> 适合：后端、AI、Prompt 工程

## 1. 工作包目标

将岗位 JD 原文解析为结构化 `ParsedJD`，并提供后端接口用于招聘人员查看和修改硬性条件、软性要求及技能规则。

## 2. 业务背景

系统必须先明确岗位要求，才能进行硬性过滤和排序。JD 规则必须可解释、可执行、可版本化，不能由 Agent 动态生成任意代码。

## 3. 前置依赖

- 技术负责人提供 `ParsedJD` Schema；
- 技术负责人提供模型调用封装；
- 技术负责人提供 `job_versions` 数据模型和 API 约定；
- 需要与 WP-07 的 JD 页面联调。

## 4. 建议目录

```text
backend/app/services/jd/
  jd_parser.py
  jd_prompt.py
  jd_validator.py
  jd_rules.py
backend/app/api/v1/jobs.py
backend/tests/jd/
  test_jd_parser.py
  test_jd_rules.py
  fixtures/
```

## 5. 输出结构草案

```python
class RuleCondition(BaseModel):
    rule_id: str
    type: str
    operator: str
    value: str | int | list[str] | None
    mandatory: bool
    evidence: list[EvidenceRef]

class ParsedJD(BaseModel):
    title: str | None
    education: RuleCondition | None
    min_years: RuleCondition | None
    required_skills: list[RuleCondition]
    preferred_skills: list[RuleCondition]
    certificates: list[RuleCondition]
    soft_requirements: list[str]
    missing_fields: list[str]
    parse_status: str
```

## 6. 规则要求

支持的操作符：

```text
gte
lte
eq
in
all_of
any_of
```

示例：

```json
{
  "required_skills": [
    {"type": "skill", "operator": "all_of", "value": ["Java"]},
    {"type": "skill", "operator": "any_of", "value": ["Spring Boot", "Spring"]}
  ]
}
```

约束：

- 硬性条件默认使用 AND；
- 同一技能组可以使用 all_of 或 any_of；
- 不允许模型生成 Python 代码；
- 不允许模型自动改变权重；
- 不确定的规则进入 `missing_fields`；
- 每条规则必须绑定 JD 原文证据。

## 7. 修改和版本要求

- 修改已解析 JD 必须生成新的 `job_version`；
- 旧任务继续引用旧版本；
- 保存前执行 Schema 校验；
- 保存成功后返回新版本号和变更摘要；
- 不能删除仍被任务引用的历史版本。

## 8. 测试要求

至少覆盖：

- 典型 JD；
- 学历要求；
- 年限要求；
- 必备技能；
- 加分技能；
- 证书；
- 软性要求；
- 模糊或缺失要求；
- 修改规则后版本增加；
- 旧任务版本不变。

## 9. 禁止修改

- 不修改前端页面；
- 不修改筛选和排序算法；
- 不修改 Agent 工具；
- 不直接修改数据库表结构；
- 不实现任意代码执行。

## 10. 给 AI 的复制提示词

> 你是本项目的 JD 解析助手。请阅读总体说明和 WP-04 任务书。先复述 ParsedJD 结构、支持的操作符、证据要求、版本规则和禁止事项。确认后实现 JD 解析器、校验器、版本化编辑接口和测试。不要让模型生成可执行代码或最终筛选结论。完成后运行测试并反馈真实结果。

## 11. 验收标准

- 5 份样例 JD 可解析；
- 硬性和软性要求分开；
- 每条硬性规则有证据；
- 支持 all_of / any_of；
- 修改生成新版本；
- 旧任务不受影响；
- 测试真实通过并记录。

## 12. 交付报告模板

```text
工作包：WP-04
负责人：
提交时间：
分支/Commit：
接口清单：
支持规则：
测试命令：
测试结果：
已知限制：
未解决事项：
AI 使用说明：
```
