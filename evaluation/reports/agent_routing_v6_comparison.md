# Agent LLM 路由 V5→V6 工程可靠性对比

- 日期：2026-12-21
- V5 真实评测：`1ea56ba`
- V6 实现：`26956f4`
- 固定数据集：`evaluation/agent_routing_cases.json`，20 条（其中 5 条进入 LLM 兜底）
- 真实模式：临时 `LLM_MODE=real`，不修改 `.env`，不输出 API Key
- V6 目标：解决真实评测暴露的重复建客户端、缺少请求超时/熔断、缺少 Token Usage 可观测性问题。

## 1. V6 工程改动

### 1.1 LLM 客户端复用与超时

- `llm_gateway.py` 增加 OpenAI-compatible 客户端缓存（按 base_url、API Key、model、timeout 缓存，最多缓存 4 个配置；仅驻留进程内存，不落盘）；
- 新增 `LLM_REQUEST_TIMEOUT_SECONDS=15`，默认请求超时 15 秒；
- 每次请求的 `usage` 通过 `complete_json_with_usage()` 返回，原有 `complete_json()` 保持兼容。

### 1.2 Token Usage 可观测

- 新增 `LLMUsage(prompt_tokens, completion_tokens, total_tokens)`；
- 路由层按单次调用捕获 usage，避免共享客户端下的并发串用；
- `IntentDecision`、Graph 状态、`agent_message` SSE 事件和路由评测报告增加：
  - `routing_prompt_tokens`
  - `routing_completion_tokens`
  - `routing_total_tokens`
  - `routing_model_calls`
- 路由报告 JSON/CSV/Markdown 增加模型调用次数和 Token Usage 汇总。

### 1.3 路由熔断

- `LLMRouterCircuitBreaker`：进程内线程安全熔断器；
- 默认连续失败 `3` 次打开，冷却 `60s` 后允许一次半开探测；
- 熔断期间不发真实模型请求，直接返回 `routing_source=llm_circuit_open`，继续由安全 `unknown` 兜底；
- 探测成功重置失败计数，探测失败重新打开；
- 可用配置：`AGENT_LLM_CIRCUIT_FAILURE_THRESHOLD=3`、`AGENT_LLM_CIRCUIT_RECOVERY_SECONDS=60`。

## 2. 真实 DeepSeek 对比

| 指标 | V5 真实（`1ea56ba`） | V6 真实（`26956f4`） |
|---|---:|---:|
| 路由通过 | 20/20（100%） | 20/20（100%） |
| LLM 兜底命中 | 5/5 | 5/5 |
| 分类平均耗时 | 331.05 ms | 250.76 ms |
| 分类 P95 | 743.00 ms | 1255.25 ms |
| 5 条 LLM 请求耗时 | 4174 / 507 / 644 / 743 / 548 ms | 1961 / 1255 / 613 / 605 / 576 ms |
| 模型调用次数 | 未采集 | 5 |
| Prompt Tokens | 未采集 | 3076 |
| Completion Tokens | 未采集 | 278 |
| Total Tokens | 未采集 | 3354 |

结论：

- 两次真实评测均为 20/20，5 条 LLM 兜底全部命中；
- V6 首次调用最大延迟由 4.17s 降到 1.96s，20 条平均分类耗时由 331ms 降到 251ms；
- 由于单次运行波动较大，V6 P95 本轮为 1255ms（高于 V5 的 743ms），不能据此宣称稳定 SLA 提升；需要多轮真实采样和 P99；
- V6 已能准确采集 5 次模型调用共 3354 tokens，每次约 649–690 tokens，后续可结合价格表计算单次路由成本。

## 3. 自动化与回归

- 后端全量：`228 passed in 79.52s`
- V6 网关/路由定向测试：`17 passed in 4.11s`
- Ruff/Mypy：通过
- 路由脚本化回归：20/20（模型调用 0，Token 0，验证 mock 不偷调模型）
- 53 条 Agent 回归：53/53（Agent 平均/P95 `51.53 / 64.65 ms`）
- 33 条困难集：33/33（Agent `49.94 / 59.18 ms`）
- 5 条对象引用：5/5（Agent `53.67 / 56.23 ms`）
- V4 工具可靠性故障注入：10/10

## 4. 口径与剩余风险

1. 熔断器是单进程内存状态，Uvicorn 多 worker 或未来多实例部署时需要迁移到 Redis 共享状态。
2. 客户端缓存按进程复用；修改 `.env` 后需要重启服务或显式清理缓存。
3. V6 真实评测仍为单轮 20 条、5 次 LLM 调用的小样本；P95/P99、并发和多轮稳定性需要继续采。
4. 首次真实调用仍有约 1.96s 长尾，后续可增加连接预热和独立超时/重试预算。
5. Token Usage 只在模型正常返回响应时可得；网络超时没有 usage，不能计算失败调用成本。

## 5. 报告索引

- V5 真实：`evaluation/reports/agent_routing_v5_real.*`
- V6 真实：`evaluation/reports/agent_routing_v6_real.*`
- V6 脚本化：`evaluation/reports/agent_routing_v6.*`
- V6 回归：`agent_regression_v6.*`、`agent_optimization_v6.*`、`agent_entity_v6.*`、`tool_resilience_v6.*`
