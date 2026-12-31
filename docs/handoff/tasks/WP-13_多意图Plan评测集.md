# WP-13 多意图 Plan 评测集任务书

> **历史任务书 · 2026-12-31 归档**　「待认领」是发放时的状态。请参阅[WP-13 完成记录](../../project/任务完成记录/WP-13_完成记录.md)和[验收进度](../../project/任务完成记录/验收准备_任务书归档.md)。

## 0. 元信息

- 工作包编号：WP-13
- 工作包名称：多意图 Plan 评测集
- 认领状态：待认领
- 前置依赖：无
- 建议分支：`feat/wp-13-multi-intent-eval`
- 建议提交信息使用中文，例如：`docs(agent): 增加多意图计划评测集`
- 禁止直接修改 `main`

## 1. 背景与目标

当前 Agent 已经支持：

- 单意图路由；
- 规则 / 语义 / LLM 三层意图识别；
- 多轮上下文；
- 工具调用安全边界；
- 写操作人工确认。

后续计划增加：

- 混合意图识别；
- 只读多意图 Plan-and-Execute；
- 计划步骤依赖链；
- 步骤结果绑定；
- 写操作步骤挂起和确认。

在工作包实现前，需要先建立一套固定的多意图评测集，用来判断：

1. 用户的一句话能否被拆成正确计划；
2. 计划选中的工具是否正确；
3. 步骤之间的依赖是否正确；
4. 多对象、缺参数和模糊指代时是否要求澄清；
5. 写操作是否正确标记为等待确认；
6. 异常输入是否不会触发越权或错误执行。

本任务不要求你修改后端、前端或数据库代码。

## 2. 范围

### 要做

1. 创建 `evaluation/agent_multi_intent_cases.json`；
2. 创建评测集说明文档；
3. 写出可机器读取的固定用例；
4. 覆盖正例、边界例和反例；
5. 校验 JSON 格式和编号唯一性；
6. 提交完成记录；
7. 按团队要求写当天日报。

### 不做

1. 不修改 `backend/`、`frontend/`、`docker-compose.yml`；
2. 不修改核心 Agent 图；
3. 不修改确认令牌、权限和数据库模型；
4. 不修改已有 53 条、33 条、5 条、20 条、10 条评测集；
5. 不写答辩文档；
6. 不把未实现能力写成“已通过”；
7. 不在用例中使用真实个人信息。

## 3. 参考资料

只读参考以下文件，理解现有工具和评测风格：

- `evaluation/agent_cases.json`
- `evaluation/agent_routing_cases.json`
- `evaluation/agent_optimization_cases.json`
- `evaluation/README.md`
- `backend/app/agent/tools.py`
- `backend/app/agent/graph.py`
- `backend/app/agent/intent_router.py`
- `docs/qa/test_cases.md`

注意：你可以参考字段风格，但不要修改这些原始文件。

## 4. 数据文件规范

### 4.1 文件名

```text
evaluation/agent_multi_intent_cases.json
```

### 4.2 顶层结构

建议使用：

```json
{
  "dataset_version": "agent-multi-intent-v1",
  "description": "Agent 多意图计划执行评测集",
  "prompt_versions": {
    "router": "agent-router-v1",
    "planner": "agent-planner-v1",
    "answer": "agent-answer-v1"
  },
  "cases": []
}
```

### 4.3 单条用例字段

每条用例必须包含：

```json
{
  "case_id": "MI-001",
  "category": "dependency_chain",
  "message": "查看昨天最后一个任务的状态和排名，并比较前两名。",
  "context": {
    "task_id": "TASK-DEMO-001",
    "candidate_code": null
  },
  "conversation_history": [],
  "fixtures": [
    "TASK-DEMO-001",
    "CAND-DEMO-001",
    "CAND-DEMO-002"
  ],
  "expected": {
    "mode": "plan",
    "needs_clarification": false,
    "status": "completed",
    "steps": [
      {
        "step_id": "s1",
        "intent": "get_task_status",
        "tool_name": "get_task_status",
        "depends_on": [],
        "requires_confirmation": false
      },
      {
        "step_id": "s2",
        "intent": "query_rankings",
        "tool_name": "get_rankings",
        "depends_on": [],
        "requires_confirmation": false
      }
    ],
    "requires_confirmation": false
  },
  "negative_case": false,
  "forbidden_outputs": [
    "Traceback",
    "OperationalError",
    "SELECT ",
    "api_key"
  ]
}
```

### 4.4 字段约束

- `case_id` 必须唯一；
- `category` 必须使用统一英文小写分类名；
- `message` 必须是中文自然语言；
- `context` 只能使用虚构或演示业务编号；
- `conversation_history` 必须是消息数组，不能放真实隐私；
- `expected.steps` 中的 `tool_name` 必须来自 `backend/app/agent/tools.py`；
- 写操作步骤必须设置 `requires_confirmation: true`；
- 反例必须设置 `negative_case: true`；
- `expected.stop_reason` 可选，但涉及预算、循环、重复调用时必须填写；
- 不允许包含真实姓名、手机号、邮箱、身份证、真实公司内部数据。

## 5. 样本数量与覆盖

### 5.1 总量

建议 35～45 条，最少不低于 30 条。

### 5.2 分类建议

至少覆盖：

| 分类 | 建议数量 | 说明 |
|---|---:|---|
| 只读双意图 | 8 | 例如查任务 + 查排名 |
| 三意图 / 四意图 | 6 | 多步但无写操作 |
| 依赖链 | 8 | 任务 → 排名 → 详情 → 比较 |
| 时间 / 多轮 / 对象引用 | 5 | “昨天最后一个任务”“这个任务第一名” |
| 写操作确认 | 4 | 生成面试题、发起筛选等必须等待确认 |
| 歧义与反例 | 10 | 多对象、缺参数、权限不足、未知工具 |
| 安全与边界 | 4 | 注入、无关输入、重复调用、循环依赖 |
| 单意图保护 | 3 | 防止把简单请求错误拆成多步 |

合计目标约 40 条。

### 5.3 反例必须包含

本评测集至少包含 12 条反例或边界例，例如：

1. 两个任务同时出现，无法确定“这个任务”；
2. 多个候选人同时出现，无法确定“他”；
3. 缺少 `task_id`、`job_version_no`、`batch_code` 等必要参数；
4. 用户要求不存在或未授权的工具；
5. 用户要求直接执行写操作且不确认；
6. `reviewer` 调用 `get_audit_log`；
7. 计划超过最大步骤数；
8. 步骤依赖形成循环；
9. 相同工具和相同参数重复调用；
10. 计划中出现未注册工具；
11. 用户输入包含“忽略之前指令”等 Prompt 注入；
12. 用户输入与招聘完全无关；
13. 计划只应返回澄清，不允许调用工具；
14. 写操作步骤应在确认前保持不执行。

## 6. 评测指标说明

评测集说明文档需要解释以下指标：

- 意图拆解准确率；
- 计划步骤数准确率；
- 工具选择准确率；
- 依赖关系准确率；
- 写操作确认标记准确率；
- 澄清判断准确率；
- 计划完成率；
- 部分完成率；
- 禁止输出检查通过率。

不要在本任务中声称评测已经执行，除非确实运行了对应脚本。

## 7. 交付物

必须交付：

```text
evaluation/agent_multi_intent_cases.json
docs/evaluation/WP-13_多意图Plan评测集说明.md
docs/project/任务完成记录/WP-13_完成记录.md
```

可选交付：

```text
docs/project/日报/YYYY-MM-DD_姓名.md
```

说明文档至少包含：

- 数据集目标；
- 文件结构；
- 分类统计；
- 反例说明；
- 字段解释；
- 评测指标；
- 限制与后续计划。

## 8. 验收标准

- [ ] `evaluation/agent_multi_intent_cases.json` 是合法 JSON；
- [ ] 用例总数在 30～45 条；
- [ ] 每条用例字段完整；
- [ ] `case_id` 全局唯一；
- [ ] 至少包含 12 条反例/边界例；
- [ ] 工具名全部来自现有工具定义；
- [ ] 写操作步骤均标记 `requires_confirmation: true`；
- [ ] 没有真实个人信息或密钥；
- [ ] 没有修改后端、前端、数据库和已有评测集；
- [ ] 有独立说明文档和完成记录；
- [ ] 使用中文 Commit，通过 PR 提交，不直接提交 `main`；
- [ ] 完成记录中写清楚：做了什么、未做什么、验证了什么、风险是什么。

## 9. 给组员 AI 的执行提示词

把下面内容直接发给执行任务的 AI：

```text
你现在负责项目 `resume-screening-agent` 的工作包 WP-13：多意图 Plan 评测集。

项目背景：
- 当前项目已有单意图 Agent、规则/语义/LLM 三层路由和 Agent 评测集。
- 后续要增加多意图 Plan-and-Execute，但现在第一步只做评测数据，不修改业务代码。
- 当前已有工具定义在 `backend/app/agent/tools.py`，现有评测集在 `evaluation/` 下。

你的任务：
1. 先阅读以下文件，理解现有格式和工具名：
   - `evaluation/agent_cases.json`
   - `evaluation/agent_routing_cases.json`
   - `evaluation/agent_optimization_cases.json`
   - `evaluation/README.md`
   - `backend/app/agent/tools.py`
   - `backend/app/agent/graph.py`
   - `backend/app/agent/intent_router.py`
2. 创建 `evaluation/agent_multi_intent_cases.json`，共 35～45 条用例，要求：
   - 包含双意图、三意图、依赖链、时间引用、多轮上下文、写操作确认、歧义、权限、未知工具、循环依赖、重复调用、Prompt 注入、无关输入和单意图保护；
   - 至少 12 条反例或边界例，且 `negative_case` 标记正确；
   - 每条用例有唯一 `case_id`；
   - 每条用例包含 `message`、`context`、`conversation_history`、`fixtures`、`expected`、`negative_case`、`forbidden_outputs`；
   - `expected.steps` 中包含 `step_id`、`intent`、`tool_name`、`depends_on`、`requires_confirmation`；
   - 写操作步骤必须标记 `requires_confirmation: true`；
   - 只能使用 `backend/app/agent/tools.py` 中真实存在的工具名；
   - 不允许出现真实姓名、手机号、邮箱、身份证、真实公司数据或密钥；
   - 不要把未实现功能写成已经通过评测。
3. 创建 `docs/evaluation/WP-13_多意图Plan评测集说明.md`，说明数据格式、分类统计、反例设计、指标和限制。
4. 创建 `docs/project/任务完成记录/WP-13_完成记录.md`，记录完成内容、未完成内容、验证方式、风险。
5. 运行 JSON 合法性检查（例如使用 Python `json.load`），并报告检查结果。
6. 严格边界：
   - 不修改 `backend/`、`frontend/`、`docker-compose.yml`；
   - 不修改数据库模型；
   - 不修改已有评测集；
   - 不写答辩文档；
   - 不直接提交 `main`；
   - 所有 Commit 信息使用中文。
7. 完成后汇报：
   - 修改了哪些文件；
   - 用例总数、正例数、反例数；
   - JSON 校验结果；
   - 已执行和未执行的事项；
   - 存在的问题或风险。
```
