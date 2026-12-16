# WP-11 自动评测框架

## 1. 目录

```text
evaluation/
  config.py
  metrics.py
  runner.py
  report.py
  configs/eval_config.yaml
  reports/latest.json
  reports/latest.csv
  reports/latest.md
scripts/run_evaluation.py
```

## 2. 运行

在仓库根目录执行：

```powershell
python scripts/run_evaluation.py --config evaluation/configs/eval_config.yaml
```

或指定数据/标签/报告目录：

```powershell
python scripts/run_evaluation.py `
  --config evaluation/configs/eval_config.yaml `
  --data-dir data `
  --labels data/evaluations/labels.jsonl `
  --reports-dir evaluation/reports
```

## 3. 评测范围

当前固定读取 `data/evaluations/labels.jsonl` 的 50 条用例：

- `field_extraction`：字段抽取，当前主指标为 `education.degree`；
- `hard_filter`：学历、年限、必备技能组、证书的 pass/fail/unknown；
- `ranking_evidence`：结果存在、总分降序、正向结论有证据；
- `fairness`：加入性别/年龄/籍贯噪声后排序不变，安全视图不含敏感字段；
- `degradation`：解析状态为 `partial` / `needs_manual_review` 等预期。

评测调用真实业务服务：

```text
parse_document
  -> extract_resume
  -> parse_jd
  -> evaluate_hard_conditions
  -> rank_candidates
```

当前使用 `LLM_MODE=mock` 的确定性路径，不调用真实 DeepSeek；报告元数据会明确记录模型版本为 `mock-deterministic`。

## 4. 输出文件

- `evaluation/reports/latest.json`：完整元数据、指标、失败案例和逐用例结果；
- `evaluation/reports/latest.csv`：扁平化指标表；
- `evaluation/reports/latest.md`：可直接阅读的 Markdown 报告。

## 5. 原则

- 不修改原始 labels 来让指标变好；
- 失败样本保留在报告中；
- 不把 mock 结果写成真实模型结果；
- 报告不包含姓名、电话、邮箱、性别、年龄、籍贯等敏感数据；
- 指标可由命令复现。

## 6. 已知限制

- 50 条固定标签以字段抽取、硬过滤、排序证据、公平性和降级为主，不含 Agent 对话用例；Agent 性能与工具耗时由 `scripts/evaluate/measure_performance.py` 单独采集。
- 当前评测依赖仓库内固定虚构数据，不代表真实招聘数据的线上分布。
- 公平性评测是结构性不变性检查（敏感字段不进入安全视图），不是完整统计公平性审计。