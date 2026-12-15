# JD JD-01：Java 后端开发工程师

> 虚构岗位，仅用于课程项目测试。

- 学历要求：本科（等级 2）
- 工作年限：3 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.6）：Java、Spring Boot
  - G2（any_of，权重 0.4）：MySQL、PostgreSQL
- 加分技能：Kafka、Kubernetes
- 证书要求：软件设计师
- 软性要求：
  - 具备可解释的排障思路
  - 能够书写清晰的接口文档
- 可触发 unknown 的场景：
  - 教育字段为空时学历为 unknown
  - 证书列表为空时证书条件为 unknown

## 结构化规则（供评测与规则模块读取）

```json
{
  "job_id": "JD-01",
  "title": "Java 后端开发工程师",
  "education": {
    "degree": "本科",
    "level": 2
  },
  "experience": {
    "years": 3,
    "count_full_time_only": true
  },
  "hard_conditions": {
    "education": {
      "operator": "gte",
      "level": 2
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
          "Java",
          "Spring Boot"
        ],
        "weight": 0.6
      },
      {
        "group_id": "G2",
        "relation": "any_of",
        "skills": [
          "MySQL",
          "PostgreSQL"
        ],
        "weight": 0.4
      }
    ],
    "certificates": {
      "any_of": [
        "软件设计师"
      ],
      "required": true
    }
  },
  "preferred_skills": [
    "Kafka",
    "Kubernetes"
  ],
  "soft_requirements": [
    "具备可解释的排障思路",
    "能够书写清晰的接口文档"
  ],
  "unknown_triggers": [
    "教育字段为空时学历为 unknown",
    "证书列表为空时证书条件为 unknown"
  ]
}
```
