# Agent 工具可靠性 V3→V4 消融对比

- 日期：2026-12-21
- 优化前基线：`619e0d8`
- V4 实现：`c1a6633`
- 评测模式：`LLM_MODE=mock`（固定故障注入，不消耗 DeepSeek）
- 固定用例集：`evaluation/tool_resilience_cases.json`，10 条
- 唯一策略变化：只读工具遇到瞬态故障时最多自动重试 1 次，并增加错误码、重试次数、预算保护和脱敏轨迹记录。

## 1. 策略边界

| 场景 | 是否自动重试 | 说明 |
|---|---:|---|
| 只读工具超时、连接中断、数据库临时异常 | 是，最多 1 次 | 同一逻辑工具调用最多消耗 2 次工具预算；重试前执行 `rollback()` 清理失败事务 |
| 只读工具返回 `transient_error`、`timeout`、`rate_limited`、`service_unavailable` | 是，最多 1 次 | 统一由 `tool_resilience.py` 判定 |
| 参数错误、权限错误、业务不存在 | 否 | 返回稳定 `error_code`，不浪费重试次数 |
| 未知内部异常 | 否 | 安全失败，返回通用提示，不泄露内部堆栈 |
| 写工具（新建筛选、确认 unknown、生成草稿等） | 否 | 继续走人工确认令牌，确认前不会进入执行器 |
| 工具调用预算只剩最后 1 次 | 否 | 首次失败后不继续重试，返回 `budget_exceeded` |

## 2. 故障注入消融结果

| 指标 | 优化前（V3，`619e0d8`） | 优化后（V4，`c1a6633`） | 变化 |
|---|---:|---:|---:|
| 总体通过 | 1/10（10%） | 10/10（100%） | +90 个百分点 |
| 瞬态恢复率 | 0.00 | 1.00 | +100 个百分点 |
| 重试耗尽/预算处理通过率 | 0.00 | 1.00 | +100 个百分点 |
| 不重试契约通过率 | 0.25 | 1.00 | +75 个百分点 |
| 重试策略准确率 | 0.50 | 1.00 | +50 个百分点 |
| 轨迹完整性 | 0.20 | 1.00 | +80 个百分点 |

优化前只有“写工具不重试”1 条通过；超时/数据库异常直接向上抛出，导致瞬态失败没有恢复、工具轨迹缺失完成事件、预算保护无效。V4 后 10 条故障场景全部按预期处理。

## 3. 现有 Agent 回归集

| 数据集 | V3 mock | V4 mock | 结论 |
|---|---:|---:|---|
| 原 53 条回归集 | 53/53 | 53/53 | 无回退，七项指标均为 1.0 |
| 33 条困难集 | 33/33 | 33/33 | 无回退，七项指标均为 1.0 |
| 5 条自然语言对象引用 | 5/5 | 5/5 | 无回退，适用指标均为 1.0 |

## 4. 性能观察

| 数据集 | V3 Agent 平均 / P95 | V4 Agent 平均 / P95 | V3 工具平均 / P95 | V4 工具平均 / P95 |
|---|---:|---:|---:|---:|
| 53 条回归 | 53.13 / 67.58 ms | 45.39 / 57.15 ms | 6.00 / 22.00 ms | 4.76 / 16.00 ms |
| 33 条困难集 | 53.35 / 65.34 ms | 49.46 / 61.04 ms | 6.77 / 21.00 ms | 6.10 / 18.00 ms |
| 5 条对象引用 | 63.66 / 70.64 ms | 56.44 / 62.41 ms | 4.00 / 12.00 ms | 3.20 / 7.00 ms |

以上均为单次小样本采样，正常成功路径没有发生重试，V4 相比 V3 的性能差异主要来自容器与运行噪声，不能据此宣称性能提升；V4 的收益是可靠性、可解释性和故障轨迹完整性。

## 5. 实现与验证

- 新增 `backend/app/agent/tool_resilience.py`：异常分型、瞬态错误码集合和重试判定；
- `backend/app/agent/graph.py`：只读工具有限重试、预算保护、rollback、安全失败回答；
- `backend/app/agent/executors.py`：失败结果补 `error_code`；
- `backend/app/schemas/contracts.py`：`ToolResult` 增加向后兼容字段 `error_code`、`retry_count`；
- `backend/app/services/agent.py`、`agent_confirmations.py`：调用表、SSE 事件和审计记录写入错误码与重试次数；
- 配置：`AGENT_READ_TOOL_MAX_RETRIES=1`、`AGENT_READ_TOOL_RETRY_BACKOFF_MS=50`；
- 自动化：后端全量 `211 passed in 76.55s`；新增工具可靠性测试 `11 passed`；Ruff/Mypy 通过；
- API 测试验证一次瞬态失败会留下两条 `ToolInvocation`、两条 `agent.tool_invoked` 审计，以及 `tool_started → tool_failed → tool_started → tool_completed → agent_message` 事件序列。

## 6. 口径与剩余风险

1. 本轮故障注入是确定性 mock 异常，不是 MySQL 进程宕机或网络分区演练；真实故障注入仍应在测试环境验证。
2. 当前只覆盖 Agent 只读业务工具；LLM 路由兜底和 LLM 生成超时不在本轮范围。LLM JSON 网关已有独立修复逻辑，但 QA-041 的可控模型超时仍需单独验证。
3. 重试次数目前限制为最多 2 次，默认 1 次；写操作、权限校验和参数错误永远不自动重试。
4. 还没有加入熔断器和死信队列；如果后续增加外部 HTTP 工具或 LLM 路由工具，应在其上增加熔断、限流和成本预算。
5. 失败结果中的 `error_code` 与 `retry_count` 已进入脱敏结果和 SSE 事件，前端无需新增大字段即可继续兼容。

## 7. 报告索引

- 优化前：`evaluation/reports/tool_resilience_before.*`
- 优化后：`evaluation/reports/tool_resilience_v4.*`
- Agent 回归：`evaluation/reports/agent_regression_v4.*`、`agent_optimization_v4.*`、`agent_entity_v4.*`