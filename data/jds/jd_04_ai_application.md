# JD JD-04：AI 应用开发工程师

> 虚构岗位，仅用于课程项目测试。

- 学历要求：硕士（等级 3）
- 工作年限：1 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.7）：Python、LangGraph
  - G2（any_of，权重 0.3）：Docker、LLM 应用
- 加分技能：Prompt 版本管理、FastAPI
- 证书要求：人工智能（虚构示例）
- 软性要求：
  - 重视结果可解释性
  - 遵守敏感信息隔离原则
- 可触发 unknown 的场景：
  - 仅有相近技能时技能组为 unknown
  - 应届但实习经历不计入年限

## 结构化规则（供评测与规则模块读取）

```json
{
  "job_id": "JD-04",
  "title": "AI 应用开发工程师",
  "education": {
    "degree": "硕士",
    "level": 3
  },
  "experience": {
    "years": 1,
    "count_full_time_only": true
  },
  "hard_conditions": {
    "education": {
      "operator": "gte",
      "level": 3
    },
    "experience_years": {
      "operator": "gte",
      "years": 1
    },
    "skill_groups": [
      {
        "group_id": "G1",
        "relation": "all_of",
        "skills": [
          "Python",
          "LangGraph"
        ],
        "weight": 0.7
      },
      {
        "group_id": "G2",
        "relation": "any_of",
        "skills": [
          "Docker",
          "LLM 应用"
        ],
        "weight": 0.3
      }
    ],
    "certificates": {
      "any_of": [
        "人工智能（虚构示例）"
      ],
      "required": true
    }
  },
  "preferred_skills": [
    "Prompt 版本管理",
    "FastAPI"
  ],
  "soft_requirements": [
    "重视结果可解释性",
    "遵守敏感信息隔离原则"
  ],
  "unknown_triggers": [
    "仅有相近技能时技能组为 unknown",
    "应届但实习经历不计入年限"
  ]
}
```
