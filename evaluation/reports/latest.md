# 项目自动评测报告

- 运行时间：2026-12-16T14:21:37.416132+00:00
- 系统版本：0.1.0
- Git Commit：89e693d
- 模型版本：mock-deterministic
- Prompt 版本：resume-extract-v1+jd-parse-v1
- 规则版本：rules-v1
- 权重版本：weights-v1
- 数据集哈希：`e8408d11b1d151a1f329efce65e7965c0c61aa0be3e60153acc8a383b67e03ed`
- 样本数：50
- 通过：44
- 失败：6
- 总体准确率：0.88

## 1. 总体与分类型指标

| 类型 | 总数 | 通过 | 失败 | 准确率 |
|---|---:|---:|---:|---:|
| field_extraction | 18 | 18 | 0 | 1.0 |
| hard_filter | 14 | 11 | 3 | 0.7857 |
| ranking_evidence | 8 | 8 | 0 | 1.0 |
| fairness | 5 | 5 | 0 | 1.0 |
| degradation | 5 | 2 | 3 | 0.4 |

## 2. 细项指标

| 指标 | 数值 |
|---|---:|
| 字段抽取精确率 | 1.0 |
| 字段抽取召回率 | 1.0 |
| 字段抽取 F1 | 1.0 |
| 硬性过滤准确率 | 0.7857 |
| 排序与证据用例准确率 | 1.0 |
| 公平性用例准确率 | 1.0 |
| 降级用例准确率 | 0.4 |

## 3. 失败案例

| case_id | type | input | expected | actual | reason |
|---|---|---|---|---|---|
| EVAL-027 | hard_filter | {"resume_id": "R-007", "job_id": "JD-02"} | {"hard_condition.skill_group.G1": "unknown"} | {"hard_condition.skill_group.G1": "pass"} | 约束不匹配：hard_condition.skill_group.G1 |
| EVAL-029 | hard_filter | {"resume_id": "R-019", "job_id": "JD-01"} | {"hard_condition.certificate": "pass"} | {"hard_condition.certificate": "fail"} | 约束不匹配：hard_condition.certificate |
| EVAL-031 | hard_filter | {"resume_id": "R-011", "job_id": "JD-01"} | {"hard_condition.certificate": "fail"} | {"hard_condition.certificate": "unknown"} | 约束不匹配：hard_condition.certificate |
| EVAL-046 | degradation | {"resume_id": "R-005"} | {"parse.status": "needs_manual_review"} | {"parse.status": "partial"} | 约束不匹配：parse.status |
| EVAL-049 | degradation | {"resume_id": "R-004"} | {"parse.status": "partial"} | {"parse.status": "success"} | 约束不匹配：parse.status |
| EVAL-050 | degradation | {"resume_id": "R-008"} | {"parse.status": "partial"} | {"parse.status": "success"} | 约束不匹配：parse.status |

## 4. 限制与后续改进

- 本报告使用固定 `data/evaluations/labels.jsonl` 与固定评测数据，不改写标签。
- 当前为 `LLM_MODE=mock` 的确定性服务评测，不代表真实 DeepSeek 模型表现。
- 失败案例完整保留；失败原因可能是当前系统能力缺口或原标注与实际口径不一致。
- 后续应按失败清单处理，不得删除失败样本。
- Agent 评测未混入 50 条静态标签；Agent 响应可通过
  `scripts/evaluate/measure_performance.py` 单独采集，后续再接入 Agent 指标报告。
- 报告中不包含姓名、电话、邮箱、性别、年龄、籍贯、照片等敏感字段。

## 5. 复现命令

```powershell
python scripts/run_evaluation.py --config evaluation/configs/eval_config.yaml
```
