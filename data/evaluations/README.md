# WP-01 评测数据说明

- 简历：20 份（PDF 8 / DOCX 6 / Markdown 6），清单见 `data/resumes/manifest.json`。
- JD：5 份，含学历、年限、必备/加分技能、证书、软性要求与 unknown 触发场景。
- 评测用例：50 条，分布：degradation 5 条，fairness 5 条，field_extraction 18 条，hard_filter 14 条，ranking_evidence 8 条。
- 期望字段：`data/fixtures/expected_resume_fields.json`、`expected_jd_rules.json`。
- 所有姓名、电话、邮箱、公司、学校均为虚构；电话为掩码格式，邮箱使用保留域名。
- 校验命令：`python scripts/evaluate/validate_eval_data.py`。

## JSONL 字段

| 字段 | 含义 |
|---|---|
| case_id | 唯一编号 EVAL-NNN |
| type | field_extraction / hard_filter / ranking_evidence / fairness / degradation |
| input | 输入引用，resume_id / job_id |
| expected | 期望结果，键名为点分字段路径 |
| critical | 是否关键用例 |
| labels | 兼容早期草案的标签对象 |
| notes | 用例说明 |
