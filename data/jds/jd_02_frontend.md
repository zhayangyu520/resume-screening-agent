# JD JD-02：前端开发工程师

> 虚构岗位，仅用于课程项目测试。

- 学历要求：本科（等级 2）
- 工作年限：1 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.7）：React、TypeScript
  - G2（any_of，权重 0.3）：Ant Design、Vite
- 加分技能：Node.js、Playwright
- 证书要求：无
- 软性要求：
  - 关注可访问性
  - 有组件库维护经验
- 可触发 unknown 的场景：
  - 工作日期缺失时年限为 unknown
  - 加分技能缺失不计入硬性过滤

## 结构化规则（供评测与规则模块读取）

```json
{
  "job_id": "JD-02",
  "title": "前端开发工程师",
  "education": {
    "degree": "本科",
    "level": 2
  },
  "experience": {
    "years": 1,
    "count_full_time_only": true
  },
  "hard_conditions": {
    "education": {
      "operator": "gte",
      "level": 2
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
          "React",
          "TypeScript"
        ],
        "weight": 0.7
      },
      {
        "group_id": "G2",
        "relation": "any_of",
        "skills": [
          "Ant Design",
          "Vite"
        ],
        "weight": 0.3
      }
    ],
    "certificates": {
      "any_of": [],
      "required": false
    }
  },
  "preferred_skills": [
    "Node.js",
    "Playwright"
  ],
  "soft_requirements": [
    "关注可访问性",
    "有组件库维护经验"
  ],
  "unknown_triggers": [
    "工作日期缺失时年限为 unknown",
    "加分技能缺失不计入硬性过滤"
  ]
}
```
