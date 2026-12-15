# JD JD-03：数据分析师

> 虚构岗位，仅用于课程项目测试。

- 学历要求：硕士（等级 3）
- 工作年限：3 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.6）：SQL、Python
  - G2（any_of，权重 0.4）：Spark、Tableau
- 加分技能：数据仓库、A/B 测试
- 证书要求：数据分析师（虚构示例）
- 软性要求：
  - 具备业务抽象能力
  - 能输出可复现的分析过程
- 可触发 unknown 的场景：
  - 学历低于硕士但字段明确时为 fail
  - 技能相近但无直接证据时为 unknown

## 结构化规则（供评测与规则模块读取）

```json
{
  "job_id": "JD-03",
  "title": "数据分析师",
  "education": {
    "degree": "硕士",
    "level": 3
  },
  "experience": {
    "years": 3,
    "count_full_time_only": true
  },
  "hard_conditions": {
    "education": {
      "operator": "gte",
      "level": 3
    },
    "experience_years": {
      "operator": "gte",
      "years": 3
    },
    "skill_groups": [
      {
        "group_id": "G1",
        "relation": "all_of",
        "skills": [
          "SQL",
          "Python"
        ],
        "weight": 0.6
      },
      {
        "group_id": "G2",
        "relation": "any_of",
        "skills": [
          "Spark",
          "Tableau"
        ],
        "weight": 0.4
      }
    ],
    "certificates": {
      "any_of": [
        "数据分析师（虚构示例）"
      ],
      "required": true
    }
  },
  "preferred_skills": [
    "数据仓库",
    "A/B 测试"
  ],
  "soft_requirements": [
    "具备业务抽象能力",
    "能输出可复现的分析过程"
  ],
  "unknown_triggers": [
    "学历低于硕士但字段明确时为 fail",
    "技能相近但无直接证据时为 unknown"
  ]
}
```
