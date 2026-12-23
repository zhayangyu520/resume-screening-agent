# 任务完成记录：TL-AGENT-07 真实 DeepSeek 路由与有限 ReAct 冒烟

> 负责人：杨英杰
> 完成日期：2026-12-23
> 状态：已完成小样本真实模型冒烟，结束后恢复 mock

## 1. 授权与配置

用户明确接受少量 API 费用并授权临时切换：

```text
LLM_MODE=real
LLM_API_KEY=已配置（不写入文档）
LLM_MODEL=deepseek-chat
```

重建 backend/worker 容器确认：

```text
mode=real
key_present=True
model=deepseek-chat
```

冒烟完成后已将 `.env` 恢复为：

```text
LLM_MODE=mock
```

并再次重建 backend/worker，确认容器运行模式为 mock。

## 2. 冒烟一：真实 Agent 路由

命令使用单条 `llm_fallback` 用例：

```text
帮我物色几个前端开发的坑位
expected_intent=search_jobs
```

运行命令：

```text
python scripts/evaluate/evaluate_agent_routing.py --cases <临时单例文件> --mode full --llm-provider real --output-dir <临时目录> --prefix real_smoke
```

结果：

- 路由来源：`llm`
- 模型调用：1 次
- Prompt Token：611
- Completion Token：48
- Total Token：659
- 意图准确率：1.0
- 工具选择准确率：1.0
- 分类耗时：2408.59 ms
- 结论：真实 DeepSeek 兼容接口可调用，路由 JSON 可被校验并正确路由到 `search_jobs`。

说明：报告输出在临时目录，未提交到仓库，也未修改现有评测报告。

## 3. 冒烟二：真实有限 ReAct 路径

使用 `run_react_analysis`，真实模型负责决策和回答组织，工具执行使用测试桩，并在进程内限制：

```text
agent_react_max_steps=2
agent_react_max_tool_calls=2
```

结果：

- 模式：`react`
- 执行步骤：
  1. `get_rankings` 成功；
  2. `compare_candidates` 成功；
- 计划状态：`completed`
- 停止原因：`no_progress`（测试桩两次返回相同 data，触发无进展保护）
- 回答模型正常返回可读中文结论；
- 过程中出现一次回答结构化校验修复：模型首次返回的 `status=insufficient_information` 不在允许枚举内，`generate_validated_json` 自动修复后继续；
- 真实验证了 ReAct 决策 Prompt、工具调用循环边界、回答 Prompt 和输出结构校验均能运行。

## 4. 发现与后续改进

1. `agent_answer-v1` 的输出字段 `status` 应在 Prompt 中更明确地列出允许值：
   - `completed`
   - `partial`
   - `needs_clarification`
   当前模型可能返回 `insufficient_information` 触发一次自动修复，后续增加 `agent-answer-v2` 时应显式约束。
2. ReAct 测试桩两次返回相同 data 会触发 `no_progress`，这是预期保护；真实工具链应在冒烟中返回不同观察结果。
3. 花费费率未配置时 `estimated_cost=0.0` 只表示没有估算费率，不代表实际免费。
4. 当前 `.env` 已恢复 mock，后续任何真实调用都需要重新明确授权和切换。

## 5. 结论

真实 DeepSeek 路由和有限 ReAct 链路均可运行；未暴露密钥、未提交临时报告、未改变现有 mock 评测基线。
