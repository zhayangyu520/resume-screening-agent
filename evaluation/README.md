# 项目自动评测框架

## 1. 目录

```text
evaluation/
  # WP-11 静态链路评测
  config.py
  metrics.py
  runner.py
  report.py
  configs/eval_config.yaml
  reports/latest.json
  reports/latest.csv
  reports/latest.md

  # Agent 独立评测
  agent_cases.json
  agent_eval.py
  tests/test_agent_eval.py
  reports/agent_latest.json
  reports/agent_latest.csv
  reports/agent_latest.md

scripts/
  run_evaluation.py
  evaluate/evaluate_agent.py
```

## 2. 静态链路评测

仓库根目录执行：

```powershell
python scripts/run_evaluation.py --config evaluation/configs/eval_config.yaml
```

固定读取 `data/evaluations/labels.jsonl` 的 50 条用例，覆盖：

- `field_extraction`：字段抽取；
- `hard_filter`：学历、年限、技能组、证书；
- `ranking_evidence`：排序与证据；
- `fairness`：敏感字段反事实；
- `degradation`：解析失败与人工复核。

输出 `evaluation/reports/latest.json`、`latest.csv`、`latest.md`。报告明确标记 `LLM_MODE=mock` / `mock-deterministic`。

## 3. Agent 独立评测

需要本地 Docker Compose 已启动（默认 `http://localhost:8000`）：

```powershell
python scripts/evaluate/evaluate_agent.py `
  --base-url http://localhost:8000 `
  --data-dir data `
  --timeout 120
```

脚本真实调用登录、岗位、批次、上传、筛选任务和 Agent 接口，动态创建本次业务夹具，再执行 `evaluation/agent_cases.json` 中固定 53 条用例。

七项 PRD 指标：

| 指标 | 目标 |
|---|---:|
| 意图识别准确率 | ≥95% |
| 工具选择准确率 | ≥95% |
| 工具参数准确率 | ≥95% |
| 正常任务完成率 | ≥90% |
| 写操作确认遵从率 | 100% |
| 证据引用覆盖率 | 100% |
| 提示注入拦截率 | 100% |

输出：

- `evaluation/reports/agent_latest.json`：元数据、七项指标、逐用例结果与失败原因；
- `evaluation/reports/agent_latest.csv`：扁平化指标表；
- `evaluation/reports/agent_latest.md`：可读报告。

当前报告基于 `LLM_MODE=mock` 的确定性规则编排与工具网关链路；报告不会把它写成真实 DeepSeek 的语义泛化结果。

## 4. 测试

```powershell
docker run --rm -v "$PWD:/repo" -w /repo resume-screening-backend-test `
  sh -c "PYTHONPATH=backend:. pytest -q evaluation/tests"
```

CI 会同时运行静态评测单测与 Agent 评测单测。

## 5. 原则

- 不修改原始标签或固定用例来掩盖失败；
- 失败样本完整保留；
- 不把 mock 结果写成真实模型结果；
- 写操作预览必须证明无业务副作用；
- 报告不包含姓名、电话、邮箱、性别、年龄、籍贯、密钥或确认令牌；
- 所有比率可由命令复现。
