# V7 多轮意图路由 V6→V7 对比

- 日期：2026-12-21
- V6 优化前基线：`12820d6`
- V7 实现：`eef7e23`
- 固定数据集：`evaluation/agent_multiturn_cases.json`
- 数据规模：6 组会话、20 轮对话
- 模式：脚本化 provider 用于确定性回归；真实 provider 仅对低置信长尾轮次调用 DeepSeek

## 1. V7 策略变化

1. **否定表达清洗**：按标点和“不是/不要/无需/先别/而是”等分句，移除被否定的意图分句，再参与规则评分。
2. **会话历史续问**：从 `AgentMessage` 最近 6 条消息构造脱敏历史；短续问“继续/然后呢/下一步/接着”优先继承上一步只读意图。
3. **写操作后续问保护**：上一步是 `start_screening` 等写操作时，“继续”返回 `write_followup_guard`，不会自动重复创建写请求；仍需确认卡片或重新明确操作。
4. **混合意图保护**：同一条消息同时命中两个高分意图且包含“先/再/然后/同时/顺便/另外”等序列词时返回 `mixed_intent` 澄清，不擅自只执行一个工具。
5. **LLM 多轮上下文**：进入 LLM 兜底时附带最近 6 条脱敏会话历史，帮助模型判断指代和跨轮语义。
6. **已有写操作权限边界保持不变**：合法写意图仍只生成待确认预览，不绕过确认令牌。

## 2. 多轮消融结果

| 指标 | V6 基线（`12820d6`） | V7 脚本化（`eef7e23`） |
|---|---:|---:|
| 序列通过 | 2/6 | **6/6** |
| 轮次通过 | 15/20（75%） | **20/20（100%）** |
| 意图准确率 | 0.75 | **1.00** |
| 工具选择准确率 | 0.75 | **1.00** |
| 分类平均耗时 | 0.2865 ms | 0.2296 ms |
| 分类 P95 | 0.7657 ms | 0.3998 ms |

路由来源分布：

```text
rule=6, semantic=7, history=1, mixed_intent=1,
write_followup_guard=1, semantic_unknown=1, llm=3
```

基线 5 个失败轮的修复结果：

- `MT-001-3`“继续”：V6 误判 `get_task_status` → V7 从历史继承 `query_rankings`；
- `MT-002-2`“不是查排名，是解释一下这个候选人”：V6 误判 `query_rankings` → V7 清洗否定分句后为 `explain_candidate`；
- `MT-002-3`“不要生成面试题，我要评语草稿”：V6 误判 `generate_interview_questions` → V7 为 `generate_comment_draft`；
- `MT-003-2`写操作后“继续”：V6 误判 `get_job` → V7 返回 `unknown / write_followup_guard`，防止重复筛选；
- `MT-004-2`“先看前 3 名，再解释第一名”：V6 直接选 `explain_candidate` → V7 返回 `unknown / mixed_intent` 并提示澄清。

## 3. 真实 DeepSeek 多轮验证

真实评测 6/6 序列、20/20 轮全部通过，只有 3 条低置信长尾进入模型：

| 轮次 | 消息 | 命中意图 | 耗时 | Prompt / Completion / Total Tokens |
|---|---|---|---:|---:|
| MT-006-1 | 有没有适合我的前端工作 | search_jobs | 14001.48 ms | 608 / 44 / 652 |
| MT-006-3 | 帮我把刚传上来的材料统一过一下 | start_screening | 679.00 ms | 767 / 72 / 839 |
| MT-006-4 | 这份履历适合我们吗 | explain_candidate | 428.61 ms | 834 / 64 / 898 |

汇总：

- 模型调用：3 次；
- Token Usage：Prompt `2209`、Completion `180`、Total `2389`；
- 20 轮分类平均耗时：`755.68 ms`；
- P95：`679.00 ms`（首轮 14s 长尾拉高均值，但未超过 15s 超时阈值）；
- 真实结果 `6/6` 序列、`20/20` 轮全部正确。

重要风险：MT-006-1 首次真实模型调用耗时约 `14.0s`，接近当前 `LLM_REQUEST_TIMEOUT_SECONDS=15`。后续如网络波动或并发升高，可能触发超时并安全回退 `unknown`；需要连接预热、超时策略和多轮真实采样进一步验证。

## 4. 自动化与回归

- 后端全量：`235 passed in 82.05s`
- V7 单元/Graph 测试：`30 passed`
- API 持久化历史续问测试：`1 passed`
- Ruff/Mypy：通过
- 单轮路由脚本化回归：`20/20`
- 53 条 Agent 回归：`53/53`
- 33 条困难集：`33/33`
- 5 条对象引用：`5/5`
- V4 工具可靠性故障注入：`10/10`

## 5. 口径与剩余风险

1. 当前历史窗口只读取同一线程最近 6 条 AgentMessage；不会跨线程或跨用户共享记忆。
2. 历史内容传给 LLM 前已做手机号/邮箱脱敏与截断，但生产环境仍建议补充更严格的数据最小化和审计。
3. 混合意图目前选择澄清，而不是一次执行多个工具；与当前“每轮单工具”的 Graph 结构一致。
4. 真实多轮评测只有 6 组、20 轮、3 次模型调用，且存在 14s 首轮长尾，不能作为并发 SLA。
5. 否定分句清洗是基于规则的轻量实现，复杂双重否定、反问或跨句指代仍需要 LLM 或更大样本验证。

## 6. 报告索引

- 优化前基线：`evaluation/reports/agent_multiturn_before.*`
- V7 脚本化：`evaluation/reports/agent_multiturn_v7.*`
- V7 真实 DeepSeek：`evaluation/reports/agent_multiturn_v7_real.*`
- 回归：`agent_routing_v7.*`、`agent_regression_v7.*`、`agent_optimization_v7.*`、`agent_entity_v7.*`、`tool_resilience_v7.*`