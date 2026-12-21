# LLM 路由稳定性 V7→V8 对比

- 日期：2026-12-21
- V7 真实多轮评测：`eef7e23`
- V8 实现：`9c3d2b9`（显式重试、预热、成本字段）、`23f7907`（重复采样与 LLM 分位统计）
- 固定数据集：`evaluation/agent_multiturn_cases.json`（6 组、20 轮）
- 真实模式：临时 `LLM_MODE=real`，不修改 `.env`，不输出 API Key

## 1. V8 工程改动

1. **显式传输重试**
   - OpenAI SDK 内部重试设为 `max_retries=0`，避免隐式重试导致耗时和成本不可解释；
   - 网关自己只对 `APITimeoutError`、`APIConnectionError`、`RateLimitError`、`InternalServerError`、HTTP 429/5xx 和空响应重试；
   - 默认 `LLM_MAX_RETRIES=1`，退避 `LLM_RETRY_BACKOFF_SECONDS=0.5`；
   - 参数错误、权限错误不重试，JSON Schema 修复继续由 `generate_validated_json` 处理。

2. **客户端连接池预热**
   - FastAPI lifespan 在 `LLM_MODE=real` 时调用 `warm_default_llm_client()`，预初始化缓存客户端连接池；
   - 只构造客户端，不发送付费模型请求；
   - 评测脚本在真实 provider 运行前同样预热，并在 `--repeat 3` 的同进程多轮采样中复用客户端。

3. **成本采样**
   - `LLMUsage.estimated_cost()` 按可配置的每百万 Token 输入/输出费率计算；
   - `LLM_INPUT_COST_PER_MILLION`、`LLM_OUTPUT_COST_PER_MILLION` 默认 `0`，不伪造真实价格；
   - 报告输出 Prompt/Completion/Total Tokens 和 `estimated_cost`。

4. **真实分位采样**
   - 多轮评测支持 `--repeat N` 同进程重复采样；
   - 输出总体分类延迟和 LLM 专属延迟的 P50/P95/P99/Max；
   - 3 轮采样共 18 组会话、60 轮、9 次真实模型调用。

## 2. 真实 DeepSeek 采样对比

| 指标 | V7 真实（1 轮） | V8 真实（3 轮） |
|---|---:|---:|
| 会话通过 | 6/6 | **18/18** |
| 轮次通过 | 20/20 | **60/60** |
| 模型调用 | 3 | 9 |
| Prompt Tokens | 2209 | 6627 |
| Completion Tokens | 180 | 501 |
| Total Tokens | 2389 | 7128 |
| LLM 调用耗时范围 | 4174 / 679 / 429 ms（V7） | 348–1478 ms |
| LLM 平均耗时 | 未统计分位（约 1.5s） | 599.29 ms |
| LLM P50 | 未统计 | 500.93 ms |
| LLM P95 | 未统计 | 1478.41 ms |
| LLM P99 / Max | 4174 ms 首请求长尾 | 1478.41 ms |
| 全量分类 P99 / Max | 4174 ms | 1478.41 ms |
| `estimated_cost` | 未采集 | 0.0（费率未配置） |

3 轮内 9 次真实调用分布：

```text
1478 / 524 / 400 / 348 / 612 / 655 / 433 / 501 / 442 ms
```

结论：

- 本轮 9 次真实模型调用全部成功，没有出现 V7 的 14s 首请求长尾；
- 本轮 LLM P50 约 501ms，P95/P99/Max 约 1478ms；
- 全量 60 轮分类平均 90.08ms、P50 0.33ms、P95 523.98ms、P99 1478.41ms；
- 本轮验证了客户端预热 + 同进程复用 + 显式重试策略的工程链路，但 9 个 LLM 样本仍不足以作为生产 SLA，需要更多日期和更高并发采样。

## 3. 自动化与回归

- 后端全量：`239 passed in 79.73s`
- V8 网关测试：`6 passed in 1.77s`
- Ruff/Mypy：通过
- V8 脚本化多轮：`6/6` 序列、`20/20` 轮，模型调用 0、Token 0
- V8 单轮路由：`20/20`
- V8 后 53 条回归：`53/53`
- V8 后 33 条困难集：`33/33`
- V8 后 5 条对象引用：`5/5`
- V4 工具可靠性：`10/10`

## 4. 口径与剩余风险

1. 客户端预热只预初始化 Python/OpenAI/httpx 客户端与连接池，不建立到 DeepSeek 的已认证 TLS 连接；真正的网络冷启动仍可能受网络环境影响。
2. 显式传输重试最多可配置 3 次，默认 1 次；超时 15s + 1 次重试的最坏等待时间可能较长，后续应结合业务 SLA 调整路由专用超时。
3. 成本默认费率为 0，`estimated_cost=0.0` 不代表真实免费；需要部署方按供应商账单配置 `LLM_INPUT_COST_PER_MILLION`、`LLM_OUTPUT_COST_PER_MILLION`。
4. 9 次真实 LLM 调用和 60 轮分类样本仍是小样本，未做并发压测；P99 仅代表本轮样本。
5. 熔断器仍为单进程内存状态，多实例部署需迁移 Redis。

## 5. 报告索引

- V7 真实：`evaluation/reports/agent_multiturn_v7_real.*`
- V8 真实 3 轮：`evaluation/reports/agent_multiturn_v8_real.*`
- V8 脚本化多轮：`evaluation/reports/agent_multiturn_v8.*`
- V8 回归：`agent_routing_v8.*`、`agent_regression_v8.*`、`agent_optimization_v8.*`、`agent_entity_v8.*`、`tool_resilience_v8.*`