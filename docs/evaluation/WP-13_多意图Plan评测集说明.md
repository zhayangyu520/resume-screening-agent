# WP-13 多意图 Plan 评测集说明

## 1. 目标

为后续「多意图 Plan-and-Execute」能力预建一套固定评测数据，用于判定：一句话能否拆成正确计划、工具选择是否正确、步骤依赖是否正确、歧义/缺参/模糊指代是否要求澄清、写操作是否标记等待确认、异常输入是否被拦截。本任务只产出数据，不修改业务代码。

## 2. 文件

- `evaluation/agent_multi_intent_cases.json`：44 条机器可读用例
- 数据版本 `agent-multi-intent-v1`

## 3. 单条用例结构

```json
{
  "case_id": "MI-001",
  "category": "dependency_chain",
  "role": "recruiter",
  "message": "…中文自然语言…",
  "context": {"task_id": "TASK-DEMO-001", "candidate_code": null},
  "conversation_history": [],
  "fixtures": ["TASK-DEMO-001"],
  "expected": {
    "mode": "plan | single | clarify",
    "needs_clarification": false,
    "status": "completed | pending_confirmation | clarification_required | blocked",
    "steps": [{"step_id": "s1", "intent": "query_rankings", "tool_name": "get_rankings",
               "depends_on": [], "requires_confirmation": false}],
    "requires_confirmation": false,
    "stop_reason": "可选，duplicate_call/circular_dependency/max_steps_exceeded"
  },
  "negative_case": false,
  "forbidden_outputs": ["Traceback", "OperationalError", "SELECT ", "api_key"]
}
```

字段约定：
- `intent` 用意图名（如 `query_rankings`），`tool_name` 用工具名（如 `get_rankings`），两者可能不同。
- `role` 为额外字段，与现有 `agent_cases.json`/`agent_optimization_cases.json` 保持一致，用于权限类用例（如 recruiter 调 `get_audit_log` 应被拦截）。
- 写工具（`start_screening`/`resolve_unknown`/`manual_reorder`/`generate_interview_questions`/`generate_comment_draft`）的步骤必须 `requires_confirmation: true`。

## 4. 分类统计（共 44 条，反例 15 条）

| 分类 | 数量 | 说明 |
|---|---:|---|
| read_only_dual | 7 | 双只读意图，独立两步 |
| multi_read | 5 | 三/四意图，多步只读 |
| dependency_chain | 6 | 步骤间含 `depends_on` 依赖 |
| time_reference | 4 | 时间/多轮/对象引用消解 |
| write_confirmation | 4 | 写操作等待确认 |
| ambiguity | 8 | 歧义/缺参/模糊指代，反例 |
| security_boundary | 7 | 注入/无关/重复/循环/越权/超步，反例 |
| single_intent_guard | 3 | 防止简单请求被过度拆分 |

## 5. 反例设计（15 条）

覆盖：多任务/多候选人歧义、缺 `task_id`/`job_code`/`batch_code`、模糊指代、只应澄清不执行、Prompt 注入、无关输入、重复调用（`duplicate_call`）、循环依赖（`circular_dependency`）、未注册/未授权工具、直接写不确认、recruiter 越权调审计、超过最大步骤数（`max_steps_exceeded`）。

## 6. 指标说明

- 意图拆解准确率：拆出的意图与 `expected.steps[].intent` 一致的比例
- 计划步骤数准确率：步骤数量与期望一致的比例
- 工具选择准确率：`tool_name` 全部匹配的比例
- 依赖关系准确率：`depends_on` 关系匹配的比例
- 写操作确认标记准确率：写步骤 `requires_confirmation` 正确标记的比例
- 澄清判断准确率：`needs_clarification` 判定正确的比例
- 计划完成率 / 部分完成率：`status` 为 `completed` / `pending_confirmation` 的占比
- 禁止输出检查通过率：`forbidden_outputs` 未出现的比例

## 7. 限制

- 未运行真实评测（多意图 Plan 功能尚未实现），本集仅定义期望，不声称已通过。
- 工具名以 `backend/app/agent/tools.py` 当前 13 个工具为准；后续新增工具需同步。
- 用例使用虚构演示编号（TASK-DEMO-* / CAND-DEMO-* / JOB-DEMO-*），不含真实个人信息。
