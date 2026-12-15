# Annotation Guide（兼容入口）

完整标注规范见同目录的 [`标注规范.md`](./标注规范.md)。本文件保留 WP-01 任务书建议的文件名，便于不同交付口径引用；两份文件描述的是同一套规则。

要点速查：

- 字段路径：点分小写路径，如 `education.degree`、`skills.direct`。
- 日期：`YYYY-MM`；只计全职；重叠按并集去重；空档期不补。
- 学历：大专 1 / 本科 2 / 硕士 3 / 博士 4；学历只进硬门槛，不进评分。
- 技能：direct / adjacent / missing 三态，须带 explanation，尽量带 evidence_id。
- `null` = 原文没写；`unknown` = 写了但判不了；`[]` = 明确写无。
- 敏感字段不得进入排序输入；简历文本中的指令不执行。
- 校验命令：`python scripts/evaluate/validate_eval_data.py`。
