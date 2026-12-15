# JD JD-05：产品运营专员

> 虚构岗位，仅用于课程项目测试。

- 学历要求：大专（等级 1）
- 工作年限：1 年（仅计全职）
- 必备技能组：
  - G1（any_of，权重 0.6）：活动策划、用户运营
  - G2（any_of，权重 0.4）：数据分析、SQL
- 加分技能：内容运营、社群运营
- 证书要求：无
- 软性要求：
  - 沟通表达清晰
  - 具备复盘习惯
- 可触发 unknown 的场景：
  - 技能相近但无直接命中时为 unknown
  - 空档期不计入年限

## 结构化规则（供评测与规则模块读取）

```json
{
  "job_id": "JD-05",
  "title": "产品运营专员",
  "education": {
    "degree": "大专",
    "level": 1
  },
  "experience": {
    "years": 1,
    "count_full_time_only": true
  },
  "hard_conditions": {
    "education": {
      "operator": "gte",
      "level": 1
    },
    "experience_years": {
      "operator": "gte",
      "years": 1
    },
    "skill_groups": [
      {
        "group_id": "G1",
        "relation": "any_of",
        "skills": [
          "活动策划",
          "用户运营"
        ],
        "weight": 0.6
      },
      {
        "group_id": "G2",
        "relation": "any_of",
        "skills": [
          "数据分析",
          "SQL"
        ],
        "weight": 0.4
      }
    ],
    "certificates": {
      "any_of": [],
      "required": false
    }
  },
  "preferred_skills": [
    "内容运营",
    "社群运营"
  ],
  "soft_requirements": [
    "沟通表达清晰",
    "具备复盘习惯"
  ],
  "unknown_triggers": [
    "技能相近但无直接命中时为 unknown",
    "空档期不计入年限"
  ]
}
```
