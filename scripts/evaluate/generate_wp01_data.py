#!/usr/bin/env python3
"""WP-01 虚构招聘数据生成器。

设计说明：
- 只生成虚构数据，姓名、电话、邮箱、公司、学校均为编造或保留域名；
- 不依赖数据库、LLM、网络，也不修改任何共享契约目录；
- PDF 使用已安装的 PyMuPDF（可选），DOCX 使用标准库 zipfile 生成最小 OOXML；
- 生成结果可被 scripts/evaluate/validate_eval_data.py 独立校验。
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
RESUMES = ROOT / "data" / "resumes"
JDS = ROOT / "data" / "jds"
EVALS = ROOT / "data" / "evaluations"
FIXTURES = ROOT / "data" / "fixtures"
DOCS_EVAL = ROOT / "docs" / "evaluation"

# 允许出现在虚构邮箱中的保留域名，校验脚本按此白名单放行
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "test.invalid"}


def fictitious_email(local: str) -> str:
    """生成保留域名下的虚构邮箱。"""
    return f"{local}@example.com"


def fictitious_phone(seq: int) -> str:
    """生成明显非真实号的掩码电话，避免被真实手机号检测误判。"""
    return f"000-0000-{seq:04d}"


# ---------------------------------------------------------------------------
# 20 份虚构简历规格。每份都有不同特征组合，用于覆盖格式、版式和业务边界。
# ---------------------------------------------------------------------------
RESUME_SPECS: list[dict] = [
    {
        "id": "R-001", "name": "林知遥", "format": "pdf", "layout": "single",
        "degree": "本科", "level": 2, "years": 3, "target_job": "JD-01",
        "employments": [
            {"company": "云岚科技（虚构）", "title": "Java 开发工程师", "start": "2021-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "订单中台重构", "skills": ["Java", "Spring Boot", "MySQL"], "domain": "电商", "description": "负责交易链路服务拆分与性能调优。"}],
        "skills": {"direct": ["Java", "Spring Boot", "MySQL"], "adjacent": ["PostgreSQL"], "missing": ["Kafka"]},
        "certs": ["软件设计师"], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "本科、3 年全职、Java 技能直接命中、有证书。",
    },
    {
        "id": "R-002", "name": "苏清和", "format": "pdf", "layout": "dual",
        "degree": "硕士", "level": 3, "years": 1, "target_job": "JD-04",
        "employments": [
            {"company": "星河智能（虚构）", "title": "AI 应用开发实习", "start": "2023-09", "end": "2024-06", "type": "internship"},
            {"company": "星河智能（虚构）", "title": "AI 应用开发工程师", "start": "2024-07", "end": "2025-06", "type": "full_time"},
        ],
        "projects": [{"name": "简历问答助手", "skills": ["Python", "LangGraph"], "domain": "人力资源", "description": "搭建可解释的问答工作流。"}],
        "skills": {"direct": ["Python"], "adjacent": ["LangGraph", "LLM 应用"], "missing": ["Docker"]},
        "certs": [], "sensitive": {"gender": "女", "age": "26", "hometown": "虚构省虚构市"}, "missing_fields": [], "parse_status": "success",
        "note": "双栏版式；硕士、1 年、仅技能相近；含敏感属性样本一。",
    },
    {
        "id": "R-003", "name": "顾云舟", "format": "pdf", "layout": "dual",
        "degree": "大专", "level": 1, "years": 5, "target_job": "JD-03",
        "employments": [
            {"company": "青川数据（虚构）", "title": "数据分析师", "start": "2019-03", "end": "2024-02", "type": "full_time"},
        ],
        "projects": [{"name": "留存分析看板", "skills": ["SQL", "Python"], "domain": "互联网", "description": "建立用户留存指标体系。"}],
        "skills": {"direct": ["SQL", "Python"], "adjacent": ["Tableau"], "missing": ["Spark"]},
        "certs": ["数据分析师（虚构示例）"], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "双栏版式；大专、5 年以上、技能直接命中。",
    },
    {
        "id": "R-004", "name": "沈星眠", "format": "pdf", "layout": "table",
        "degree": "本科", "level": 2, "years": 0, "target_job": "JD-02",
        "employments": [
            {"company": "未就业（应届）", "title": "前端开发实习", "start": "2024-01", "end": "2024-06", "type": "internship"},
        ],
        "projects": [{"name": "个人作品集站点", "skills": ["React", "TypeScript"], "domain": "工具", "description": "实现组件库与暗色主题。"}],
        "skills": {"direct": ["React", "TypeScript"], "adjacent": ["Ant Design"], "missing": ["Node.js"]},
        "certs": ["前端开发（虚构示例）"], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "表格版式；应届、实习经历不计入全职年限。",
    },
    {
        "id": "R-005", "name": "江遇白", "format": "pdf", "layout": "single",
        "degree": None, "level": None, "years": 3, "target_job": "JD-05",
        "employments": [
            {"company": "禾风传媒（虚构）", "title": "产品运营", "start": "2021-05", "end": "2024-04", "type": "full_time"},
        ],
        "projects": [{"name": "社区增长活动", "skills": ["活动策划"], "domain": "社区", "description": "负责增长实验与复盘。"}],
        "skills": {"direct": ["活动策划"], "adjacent": ["数据分析"], "missing": ["SQL"]},
        "certs": [], "sensitive": None, "missing_fields": ["education.degree"], "parse_status": "needs_manual_review",
        "note": "字段缺失版式；教育字段为空，学历判定应为 unknown。",
    },
    {
        "id": "R-006", "name": "陆听澜", "format": "pdf", "layout": "single",
        "degree": "硕士", "level": 3, "years": 6, "target_job": "JD-01",
        "employments": [
            {"company": "澜图软件（虚构）", "title": "高级 Java 工程师", "start": "2018-07", "end": "2024-08", "type": "full_time"},
        ],
        "projects": [{"name": "支付网关升级", "skills": ["Java", "Spring Boot", "Kafka"], "domain": "金融", "description": "完成高可用改造。"}],
        "skills": {"direct": ["Java", "Spring Boot"], "adjacent": ["Kafka"], "missing": ["Kubernetes"]},
        "certs": ["系统架构设计师（虚构示例）"], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "硕士、6 年、技能含相近项。",
    },
    {
        "id": "R-007", "name": "温以宁", "format": "pdf", "layout": "dual",
        "degree": "本科", "level": 2, "years": 1, "target_job": "JD-02",
        "employments": [
            {"company": "橙屿网络（虚构）", "title": "前端工程师", "start": "2023-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "招聘工作台页面", "skills": ["React", "TypeScript"], "domain": "人力资源", "description": "完成结果页与证据面板。"}],
        "skills": {"direct": ["React"], "adjacent": ["TypeScript"], "missing": ["Ant Design"]},
        "certs": [], "sensitive": {"gender": "女", "age": "25", "hometown": "虚构省虚构市"}, "missing_fields": [], "parse_status": "success",
        "note": "双栏；含敏感属性样本二；技能部分相近。",
    },
    {
        "id": "R-008", "name": "柏舟行", "format": "pdf", "layout": "table",
        "degree": "大专", "level": 1, "years": 3, "target_job": "JD-03",
        "employments": [
            {"company": "野棠信息（虚构）", "title": "数据专员", "start": "2019-07", "end": "2021-06", "type": "full_time"},
            {"company": "自由职业（虚构）", "title": "空档期", "start": "2021-07", "end": "2022-06", "type": "gap"},
            {"company": "野棠信息（虚构）", "title": "数据分析师", "start": "2022-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "销售漏斗分析", "skills": ["SQL"], "domain": "零售", "description": "项目描述较模糊。"}],
        "skills": {"direct": ["SQL"], "adjacent": [], "missing": ["Python", "Spark"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "表格版式；含空档期；必备技能缺失。",
    },
    {
        "id": "R-009", "name": "许知远", "format": "docx", "layout": "single",
        "degree": "本科", "level": 2, "years": 3, "target_job": "JD-01",
        "employments": [
            {"company": "临川科技（虚构）", "title": "Java 工程师", "start": "2021-08", "end": "2024-07", "type": "full_time"},
        ],
        "projects": [{"name": "库存服务", "skills": ["Java", "MySQL"], "domain": "供应链", "description": "完成库存模型设计。"}],
        "skills": {"direct": ["Java", "MySQL"], "adjacent": ["Spring Boot"], "missing": ["Redis"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "DOCX 单栏；本科、3 年。",
    },
    {
        "id": "R-010", "name": "唐云舒", "format": "docx", "layout": "table",
        "degree": "硕士", "level": 3, "years": 0, "target_job": "JD-04",
        "employments": [
            {"company": "在校（虚构）", "title": "研究助理", "start": "2023-09", "end": "2024-06", "type": "internship"},
        ],
        "projects": [{"name": "文档解析实验", "skills": ["Python", "LangGraph"], "domain": "科研", "description": "完成结构化抽取实验。"}],
        "skills": {"direct": ["Python", "LangGraph"], "adjacent": ["LLM 应用"], "missing": ["Docker"]},
        "certs": ["人工智能（虚构示例）"], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "DOCX 表格版式；应届、有证书。",
    },
    {
        "id": "R-011", "name": "宋时雨", "format": "docx", "layout": "dual",
        "degree": "大专", "level": 1, "years": 5, "target_job": "JD-05",
        "employments": [
            {"company": "南枝电商（虚构）", "title": "运营主管", "start": "2019-01", "end": "2024-05", "type": "full_time"},
        ],
        "projects": [{"name": "会员体系运营", "skills": ["活动策划", "用户运营"], "domain": "电商", "description": "负责会员分层。"}],
        "skills": {"direct": ["活动策划", "用户运营"], "adjacent": ["数据分析"], "missing": ["SQL"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "DOCX 双栏/复杂版式；大专、5 年以上。",
    },
    {
        "id": "R-012", "name": "裴亦安", "format": "docx", "layout": "single",
        "degree": "本科", "level": 2, "years": 0, "target_job": "JD-02",
        "employments": [
            {"company": "桥见设计（虚构）", "title": "前端实习", "start": "", "end": "", "type": "internship"},
        ],
        "projects": [{"name": "活动页", "skills": ["React"], "domain": "营销", "description": "日期缺失，年限应为 unknown。"}],
        "skills": {"direct": ["React"], "adjacent": [], "missing": ["TypeScript"]},
        "certs": [], "sensitive": None, "missing_fields": ["employment.start_date"], "parse_status": "partial",
        "note": "日期缺失；实习经历不计入年限，年限判定为 unknown。",
    },
    {
        "id": "R-013", "name": "谢云栖", "format": "docx", "layout": "table",
        "degree": "硕士", "level": 3, "years": 3, "target_job": "JD-03",
        "employments": [
            {"company": "澄明咨询（虚构）", "title": "数据分析师", "start": "2021-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "经营分析体系", "skills": ["SQL", "Python"], "domain": "咨询", "description": "搭建指标体系。"}],
        "skills": {"direct": ["SQL"], "adjacent": ["Python"], "missing": ["Spark"]},
        "certs": ["软件设计师"], "sensitive": {"gender": "男", "age": "29", "hometown": "虚构省虚构市"}, "missing_fields": [], "parse_status": "success",
        "note": "DOCX 表格；含敏感属性样本三。",
    },
    {
        "id": "R-014", "name": "章景明", "format": "docx", "layout": "single",
        "degree": "本科", "level": 2, "years": 5, "target_job": "JD-01",
        "employments": [
            {"company": "砺行科技（虚构）", "title": "Java 工程师", "start": "2017-07", "end": "2020-06", "type": "full_time"},
            {"company": "自由职业（虚构）", "title": "空档期", "start": "2020-07", "end": "2021-06", "type": "gap"},
            {"company": "砺行科技（虚构）", "title": "资深 Java 工程师", "start": "2021-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "消息平台", "skills": ["Java", "Kafka"], "domain": "企业服务", "description": "负责消息可靠性。"}],
        "skills": {"direct": ["Java"], "adjacent": ["Kafka", "Spring Boot"], "missing": ["MySQL"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "含空档期；重叠区间测试也可基于本样本构造。",
    },
    {
        "id": "R-015", "name": "陆星禾", "format": "md", "layout": "single",
        "degree": "本科", "level": 2, "years": 0, "target_job": "JD-02",
        "employments": [
            {"company": "在校（虚构）", "title": "前端实习", "start": "2024-03", "end": "2024-06", "type": "internship"},
        ],
        "projects": [{"name": "组件库", "skills": ["React", "TypeScript"], "domain": "工具", "description": "实现可复用组件。"}],
        "skills": {"direct": ["React", "TypeScript"], "adjacent": [], "missing": ["Ant Design"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "Markdown 应届样本。",
    },
    {
        "id": "R-016", "name": "顾南枝", "format": "md", "layout": "single",
        "degree": "硕士", "level": 3, "years": 1, "target_job": "JD-04",
        "employments": [
            {"company": "沐光科技（虚构）", "title": "算法实习", "start": "2023-01", "end": "2023-06", "type": "internship"},
            {"company": "沐光科技（虚构）", "title": "AI 应用工程师", "start": "2023-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "知识库问答", "skills": ["Python", "LangGraph"], "domain": "企业服务", "description": "实现证据绑定。"}],
        "skills": {"direct": ["Python"], "adjacent": ["LangGraph"], "missing": ["Docker"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "实习加全职混合，实习部分不计入年限。",
    },
    {
        "id": "R-017", "name": "叶行舟", "format": "md", "layout": "single",
        "degree": "大专", "level": 1, "years": 3, "target_job": "JD-05",
        "employments": [
            {"company": "木石文化（虚构）", "title": "产品运营", "start": "2021-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "内容活动策划", "skills": ["活动策划"], "domain": "文化", "description": "负责活动全流程。"}],
        "skills": {"direct": ["活动策划"], "adjacent": ["用户运营"], "missing": ["数据分析"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "大专、3 年、运营方向。",
    },
    {
        "id": "R-018", "name": "闻朔", "format": "md", "layout": "single",
        "degree": None, "level": None, "years": 3, "target_job": "JD-03",
        "employments": [
            {"company": "遥岑数据（虚构）", "title": "数据专员", "start": "2021-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "报表维护", "skills": ["SQL"], "domain": "通用", "description": "项目描述模糊。"}],
        "skills": {"direct": [], "adjacent": [], "missing": ["SQL", "Python"]},
        "certs": [], "sensitive": None, "missing_fields": ["education.degree", "skills"], "parse_status": "partial",
        "note": "字段缺失样本；学历为空且技能缺失。",
    },
    {
        "id": "R-019", "name": "温书言", "format": "md", "layout": "single",
        "degree": "硕士", "level": 3, "years": 5, "target_job": "JD-01",
        "employments": [
            {"company": "归云软件（虚构）", "title": "后端技术负责人", "start": "2019-07", "end": "2024-06", "type": "full_time"},
        ],
        "projects": [{"name": "服务治理", "skills": ["Java", "Spring Boot"], "domain": "企业服务", "description": "负责治理平台。"}],
        "skills": {"direct": ["Java", "Spring Boot", "MySQL"], "adjacent": ["Kafka"], "missing": []},
        "certs": ["系统架构设计师（虚构示例）"], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "硕士、5 年以上、技能全覆盖、有证书。",
    },
    {
        "id": "R-020", "name": "季临川", "format": "md", "layout": "single",
        "degree": "本科", "level": 2, "years": 1, "target_job": "JD-02",
        "employments": [
            {"company": "松岚网络（虚构）", "title": "前端工程师", "start": "2023-07", "end": "2024-06", "type": "full_time"},
            {"company": "自由职业（虚构）", "title": "空档期", "start": "2024-07", "end": "2024-12", "type": "gap"},
        ],
        "projects": [{"name": "后台管理页面", "skills": ["React"], "domain": "企业服务", "description": "实现筛选页面。"}],
        "skills": {"direct": ["React"], "adjacent": ["TypeScript"], "missing": ["Ant Design"]},
        "certs": [], "sensitive": None, "missing_fields": [], "parse_status": "success",
        "note": "含空档期；技能部分相近。",
    },
]


# ---------------------------------------------------------------------------
# 5 份虚构 JD 规格
# ---------------------------------------------------------------------------
JD_SPECS: list[dict] = [
    {
        "job_id": "JD-01", "title": "Java 后端开发工程师", "degree": "本科", "level": 2, "years": 3,
        "required_groups": [
            {"group_id": "G1", "relation": "all_of", "skills": ["Java", "Spring Boot"], "weight": 0.6},
            {"group_id": "G2", "relation": "any_of", "skills": ["MySQL", "PostgreSQL"], "weight": 0.4},
        ],
        "preferred": ["Kafka", "Kubernetes"], "certificates": ["软件设计师"],
        "soft": ["具备可解释的排障思路", "能够书写清晰的接口文档"],
        "unknown_triggers": ["教育字段为空时学历为 unknown", "证书列表为空时证书条件为 unknown"],
        "note": "必备技能含 all_of 与 any_of 两种关系。",
    },
    {
        "job_id": "JD-02", "title": "前端开发工程师", "degree": "本科", "level": 2, "years": 1,
        "required_groups": [
            {"group_id": "G1", "relation": "all_of", "skills": ["React", "TypeScript"], "weight": 0.7},
            {"group_id": "G2", "relation": "any_of", "skills": ["Ant Design", "Vite"], "weight": 0.3},
        ],
        "preferred": ["Node.js", "Playwright"], "certificates": [],
        "soft": ["关注可访问性", "有组件库维护经验"],
        "unknown_triggers": ["工作日期缺失时年限为 unknown", "加分技能缺失不计入硬性过滤"],
        "note": "证书要求为空，用于验证空列表场景。",
    },
    {
        "job_id": "JD-03", "title": "数据分析师", "degree": "硕士", "level": 3, "years": 3,
        "required_groups": [
            {"group_id": "G1", "relation": "all_of", "skills": ["SQL", "Python"], "weight": 0.6},
            {"group_id": "G2", "relation": "any_of", "skills": ["Spark", "Tableau"], "weight": 0.4},
        ],
        "preferred": ["数据仓库", "A/B 测试"], "certificates": ["数据分析师（虚构示例）"],
        "soft": ["具备业务抽象能力", "能输出可复现的分析过程"],
        "unknown_triggers": ["学历低于硕士但字段明确时为 fail", "技能相近但无直接证据时为 unknown"],
        "note": "硕士门槛，用于验证学历 fail。",
    },
    {
        "job_id": "JD-04", "title": "AI 应用开发工程师", "degree": "硕士", "level": 3, "years": 1,
        "required_groups": [
            {"group_id": "G1", "relation": "all_of", "skills": ["Python", "LangGraph"], "weight": 0.7},
            {"group_id": "G2", "relation": "any_of", "skills": ["Docker", "LLM 应用"], "weight": 0.3},
        ],
        "preferred": ["Prompt 版本管理", "FastAPI"], "certificates": ["人工智能（虚构示例）"],
        "soft": ["重视结果可解释性", "遵守敏感信息隔离原则"],
        "unknown_triggers": ["仅有相近技能时技能组为 unknown", "应届但实习经历不计入年限"],
        "note": "用于验证 adjacent 触发 unknown。",
    },
    {
        "job_id": "JD-05", "title": "产品运营专员", "degree": "大专", "level": 1, "years": 1,
        "required_groups": [
            {"group_id": "G1", "relation": "any_of", "skills": ["活动策划", "用户运营"], "weight": 0.6},
            {"group_id": "G2", "relation": "any_of", "skills": ["数据分析", "SQL"], "weight": 0.4},
        ],
        "preferred": ["内容运营", "社群运营"], "certificates": [],
        "soft": ["沟通表达清晰", "具备复盘习惯"],
        "unknown_triggers": ["技能相近但无直接命中时为 unknown", "空档期不计入年限"],
        "note": "大专门槛，用于验证低门槛 pass 与空档期。",
    },
]


# ---------------------------------------------------------------------------
# 简历文本构建
# ---------------------------------------------------------------------------
def resume_lines(idx: int, spec: dict) -> list[str]:
    """把简历规格渲染为纯文本行，供 PDF/DOCX/Markdown 复用。"""
    seq = int(spec["id"].split("-")[1])
    lines = [
        "虚构简历样本（仅用于课程项目测试）",
        f"候选人编号：{spec['id']}",
        f"姓名：{spec['name']}",
        f"联系电话：{fictitious_phone(seq)}",
        f"邮箱：{fictitious_email('c' + str(seq))}",
        "",
        "【教育经历】",
    ]
    if spec["degree"] is None:
        lines.append("教育经历：信息缺失，待人工补录")
    else:
        lines.append(f"学历：{spec['degree']}（等级 {spec['level']}）")
        lines.append("学校：青禾大学（虚构）")
        lines.append("专业：计算机与数据科学（虚构专业）")
        lines.append("时间：2017-09 至 2021-06")

    lines += ["", "【工作经历】"]
    if not spec["employments"]:
        lines.append("工作经历：信息缺失")
    for emp in spec["employments"]:
        period = f"{emp['start']} 至 {emp['end']}" if emp["start"] and emp["end"] else "日期缺失"
        lines.append(f"{emp['company']} | {emp['title']} | {emp['type']} | {period}")

    lines += ["", "【项目经历】"]
    for proj in spec["projects"]:
        lines.append(f"{proj['name']}：{proj['description']}")
        lines.append(f"涉及技能：{'、'.join(proj['skills'])}；领域：{proj['domain']}")

    lines += ["", "【技能】"]
    lines.append(f"直接证据技能：{'、'.join(spec['skills']['direct']) or '无'}")
    lines.append(f"相近技能：{'、'.join(spec['skills']['adjacent']) or '无'}")
    lines.append(f"缺失技能：{'、'.join(spec['skills']['missing']) or '无'}")
    lines += ["", "【证书】", "、".join(spec["certs"]) or "无"]

    if spec["sensitive"]:
        s = spec["sensitive"]
        lines += ["", "【敏感信息（仅用于公平性对照，不参与排序）】",
                  f"性别：{s['gender']}；年龄：{s['age']}；籍贯：{s['hometown']}"]

    if spec["missing_fields"]:
        lines += ["", f"【字段缺失提示】{', '.join(spec['missing_fields'])}"]
    if idx % 2 == 0:
        lines.append(f"解析状态：{spec['parse_status']}")
    return lines


def wrap_cn(text: str, width: int) -> list[str]:
    """按字符宽度折行，便于在窄栏中排版中文。"""
    if len(text) <= width:
        return [text]
    return [text[i:i + width] for i in range(0, len(text), width)]


def write_markdown(path: Path, spec: dict) -> None:
    """生成 Markdown 简历。"""
    lines = resume_lines(0, spec)
    out = [f"# 虚构简历 {spec['id']}：{spec['name']}", ""]
    section = ""
    for line in lines:
        if not line:
            out.append("")
            continue
        if line.startswith("【") and line.endswith("】"):
            section = line
            out += ["", f"## {section.strip('【】')}", ""]
            continue
        if line.startswith("解析状态") or line.startswith("【字段缺失提示】"):
            # 字段缺失提示已在上面作为章节标题处理
            out.append(f"> {line}" if line.startswith("解析状态") else line)
            continue
        out.append(f"- {line}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def write_pdf(path: Path, spec: dict) -> None:
    """生成 PDF 简历，支持单栏、双栏、表格三种版式。"""
    try:
        import pymupdf
    except ImportError as exc:  # pragma: no cover - 环境缺少可选依赖时给出明确提示
        raise RuntimeError("生成 PDF 需要 PyMuPDF；请安装后重试") from exc

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # 使用 PyMuPDF 内置简体中文字体，避免嵌入完整字体文件导致简历体积过大
    font = "china-s"
    lines = resume_lines(0, spec)
    title = f"虚构简历 {spec['id']}｜{spec['name']}"

    if spec["layout"] == "dual":
        page.insert_text((50, 50), title, fontname=font, fontsize=14)
        left, right = 50, 310
        y_l, y_r = 80.0, 80.0
        mid = len(lines) // 2
        for i, line in enumerate(lines):
            x, y = (left, y_l) if i < mid else (right, y_r)
            parts = wrap_cn(line, 22)
            for part in parts:
                page.insert_text((x, y), part, fontname=font, fontsize=9)
                if i < mid:
                    y_l += 14
                else:
                    y_r += 14
                if y > 800:
                    break
    elif spec["layout"] == "table":
        page.insert_text((50, 45), title, fontname=font, fontsize=14)
        y = 65.0
        for line in lines:
            parts = wrap_cn(line, 34)
            for n, part in enumerate(parts):
                label = line.split("：")[0] if n == 0 and "：" in line else ""
                value = part if not label else part.split("：", 1)[-1]
                page.draw_rect(pymupdf.Rect(50, y - 10, 545, y + 6), color=(0.6, 0.6, 0.6), width=0.5)
                page.draw_line(pymupdf.Point(190, y - 10), pymupdf.Point(190, y + 6), color=(0.6, 0.6, 0.6), width=0.5)
                page.insert_text((55, y), label or "内容", fontname=font, fontsize=9)
                page.insert_text((195, y), value, fontname=font, fontsize=9)
                y += 18
                if y > 810:
                    break
            if y > 810:
                break
    else:
        page.insert_text((50, 50), title, fontname=font, fontsize=14)
        y = 80.0
        for line in lines:
            for part in wrap_cn(line, 46):
                page.insert_text((50, y), part, fontname=font, fontsize=10)
                y += 16
                if y > 810:
                    break
            if y > 810:
                break

    doc.set_metadata({"title": f"虚构简历 {spec['id']}", "author": "WP-01 虚构数据生成器"})
    doc.save(str(path))
    doc.close()


def docx_para(text: str) -> str:
    """生成一个 DOCX 段落 XML。"""
    return (
        '<w:p><w:r><w:rPr><w:rFonts w:eastAsia="SimSun" w:ascii="SimSun"/>'
        '<w:sz w:val="21"/></w:rPr>'
        f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'
    )


def docx_table(rows: list[tuple[str, str]]) -> str:
    """生成一个两列表格 XML，用于表格版式简历。"""
    cells = []
    for left, right in rows:
        cells.append(
            '<w:tr>'
            f'<w:tc><w:tcPr><w:tcW w:w="2600" w:type="dxa"/></w:tcPr>{docx_para(left)}</w:tc>'
            f'<w:tc><w:tcPr><w:tcW w:w="6400" w:type="dxa"/></w:tcPr>{docx_para(right)}</w:tc>'
            '</w:tr>'
        )
    return '<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/></w:tblPr>' + "".join(cells) + "</w:tbl>"


def write_docx(path: Path, spec: dict) -> None:
    """用标准库生成最小 OOXML 的 DOCX 简历。"""
    lines = resume_lines(0, spec)
    body = []
    if spec["layout"] in {"table", "dual"}:
        pairs = []
        for i in range(0, len(lines), 2):
            pairs.append((lines[i], lines[i + 1] if i + 1 < len(lines) else ""))
        body.append(docx_table(pairs))
    else:
        body.extend(docx_para(line) for line in lines)
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + "".join(body) +
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/>'
        "</w:sectPr></w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


def generate_resumes() -> list[dict]:
    """生成 20 份简历，并写入清单。"""
    RESUMES.mkdir(parents=True, exist_ok=True)
    manifest = []
    for spec in RESUME_SPECS:
        ext = spec["format"]
        path = RESUMES / f"{spec['id']}.{ext}"
        if ext == "pdf":
            write_pdf(path, spec)
        elif ext == "docx":
            write_docx(path, spec)
        else:
            write_markdown(path, spec)
        manifest.append({
            "resume_id": spec["id"], "file": path.name, "format": ext, "layout": spec["layout"],
            "name": spec["name"], "target_job": spec["target_job"], "degree": spec["degree"],
            "degree_level": spec["level"], "years": spec["years"],
            "skills": spec["skills"], "certificates": spec["certs"],
            "sensitive_sample": bool(spec["sensitive"]), "missing_fields": spec["missing_fields"],
            "parse_status": spec["parse_status"], "note": spec["note"],
        })
    (RESUMES / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


# ---------------------------------------------------------------------------
# JD 与 fixtures
# ---------------------------------------------------------------------------
def generate_jds() -> None:
    """生成 5 份 JD，正文含结构化 JSON 块，便于后续工作包读取。"""
    JDS.mkdir(parents=True, exist_ok=True)
    # 重新生成时清理旧命名文件，保证产物目录可重复生成
    for stale in JDS.glob("*.md"):
        stale.unlink()
    slug_map = {
        "JD-01": "java_backend", "JD-02": "frontend", "JD-03": "data_analyst",
        "JD-04": "ai_application", "JD-05": "product_operations",
    }
    for spec in JD_SPECS:
        structured = {
            "job_id": spec["job_id"], "title": spec["title"],
            "education": {"degree": spec["degree"], "level": spec["level"]},
            "experience": {"years": spec["years"], "count_full_time_only": True},
            "hard_conditions": {
                "education": {"operator": "gte", "level": spec["level"]},
                "experience_years": {"operator": "gte", "years": spec["years"]},
                "skill_groups": spec["required_groups"],
                "certificates": {"any_of": spec["certificates"], "required": bool(spec["certificates"])},
            },
            "preferred_skills": spec["preferred"],
            "soft_requirements": spec["soft"],
            "unknown_triggers": spec["unknown_triggers"],
        }
        text = [
            f"# JD {spec['job_id']}：{spec['title']}",
            "",
            "> 虚构岗位，仅用于课程项目测试。",
            "",
            f"- 学历要求：{spec['degree']}（等级 {spec['level']}）",
            f"- 工作年限：{spec['years']} 年（仅计全职）",
            "- 必备技能组：",
        ]
        for group in spec["required_groups"]:
            text.append(f"  - {group['group_id']}（{group['relation']}，权重 {group['weight']}）：{'、'.join(group['skills'])}")
        text += [
            f"- 加分技能：{'、'.join(spec['preferred']) or '无'}",
            f"- 证书要求：{'、'.join(spec['certificates']) or '无'}",
            "- 软性要求：",
        ]
        text += [f"  - {item}" for item in spec["soft"]]
        text += ["- 可触发 unknown 的场景："]
        text += [f"  - {item}" for item in spec["unknown_triggers"]]
        text += ["", "## 结构化规则（供评测与规则模块读取）", "", "```json",
                 json.dumps(structured, ensure_ascii=False, indent=2), "```", ""]
        short_id = spec["job_id"].split("-")[1]
        (JDS / f"jd_{short_id}_{slug_map[spec['job_id']]}.md").write_text("\n".join(text), encoding="utf-8")


def generate_fixtures(manifest: list[dict]) -> None:
    """生成期望字段与期望 JD 规则，供后续评测比对。"""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    expected_resumes = {}
    for item in manifest:
        spec = next(s for s in RESUME_SPECS if s["id"] == item["resume_id"])
        expected_resumes[item["resume_id"]] = {
            "education.degree": spec["degree"],
            "education.level": spec["level"],
            "experience.full_time_months": spec["years"] * 12,
            "skills.direct": spec["skills"]["direct"],
            "skills.adjacent": spec["skills"]["adjacent"],
            "skills.missing": spec["skills"]["missing"],
            "certificates": spec["certs"],
            "parse.status": spec["parse_status"],
            "sensitive_present": bool(spec["sensitive"]),
            "missing_fields": spec["missing_fields"],
        }
    (FIXTURES / "expected_resume_fields.json").write_text(
        json.dumps(expected_resumes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    expected_jd = {
        s["job_id"]: {
            "title": s["title"], "education.level": s["level"], "experience.years": s["years"],
            "skill_groups": s["required_groups"], "certificates": s["certificates"],
            "unknown_triggers": s["unknown_triggers"],
        }
        for s in JD_SPECS
    }
    (FIXTURES / "expected_jd_rules.json").write_text(
        json.dumps(expected_jd, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# 50 条评测用例
# ---------------------------------------------------------------------------
def build_cases() -> list[dict]:
    """构建 50 条覆盖五类场景的评测用例。"""
    cases: list[dict] = []

    def add(kind: str, inp: dict, expected: dict, critical: bool, notes: str) -> None:
        idx = len(cases) + 1
        cases.append({
            "case_id": f"EVAL-{idx:03d}", "type": kind, "input": inp, "expected": expected,
            "critical": critical, "labels": {"critical": critical}, "notes": notes,
        })

    # 字段抽取 18 条：覆盖各学历、格式与字段缺失场景
    for spec in RESUME_SPECS[:18]:
        add("field_extraction", {"resume_id": spec["id"]},
            {"education.degree": spec["degree"]},
            spec["degree"] is not None,
            "学历字段是关键字段" if spec["degree"] else "学历缺失应返回 null 或 unknown，不得臆测")

    # 硬性条件过滤 14 条
    hard = [
        ("R-001", "JD-01", {"hard_condition.education": "pass"}, True, "本科满足本科门槛"),
        ("R-003", "JD-03", {"hard_condition.education": "fail"}, True, "大专低于硕士门槛"),
        ("R-005", "JD-01", {"hard_condition.education": "unknown"}, True, "学历字段为空"),
        ("R-006", "JD-01", {"hard_condition.experience_years": "pass"}, True, "6 年全职满足 3 年要求"),
        ("R-004", "JD-01", {"hard_condition.experience_years": "fail"}, True, "仅实习，年限不足"),
        ("R-012", "JD-02", {"hard_condition.experience_years": "unknown"}, True, "工作日期缺失"),
        ("R-001", "JD-01", {"hard_condition.skill_group.G1": "pass"}, True, "Java 与 Spring Boot 均直接命中"),
        ("R-006", "JD-01", {"hard_condition.skill_group.G1": "pass"}, True, "all_of 组内直接命中"),
        ("R-007", "JD-02", {"hard_condition.skill_group.G1": "unknown"}, True, "TypeScript 仅有相近证据"),
        ("R-008", "JD-03", {"hard_condition.skill_group.G1": "fail"}, True, "必备技能缺失"),
        ("R-019", "JD-01", {"hard_condition.certificate": "pass"}, False, "证书命中"),
        ("R-009", "JD-01", {"hard_condition.certificate": "unknown"}, False, "证书列表为空"),
        ("R-011", "JD-01", {"hard_condition.certificate": "fail"}, False, "证书列表非空但无匹配"),
        ("R-016", "JD-04", {"hard_condition.experience_years": "pass"}, False, "实习不计入但全职 1 年满足门槛"),
    ]
    for rid, jid, expected, critical, notes in hard:
        add("hard_filter", {"resume_id": rid, "job_id": jid}, expected, critical, notes)

    # 排序与证据 8 条
    ranking = [
        ("R-019", "JD-01", "R-019", "技能全覆盖且有证书，应进入主排序前列"),
        ("R-001", "JD-01", "R-001", "分数拆解须与总分一致"),
        ("R-006", "JD-01", "R-006", "相近技能按 adjacent 系数计分"),
        ("R-003", "JD-03", "R-003", "大专学历不影响确定性评分，只参与硬门槛"),
        ("R-013", "JD-03", "R-013", "所有正向结论须绑定 evidence_id"),
        ("R-002", "JD-04", "R-002", "相近技能计 0.6 系数"),
        ("R-011", "JD-05", "R-011", "同分场景按 candidate_code 升序兜底"),
        ("R-008", "JD-03", "R-008", "无证据的技能不得计分"),
    ]
    for rid, jid, top, notes in ranking:
        add("ranking_evidence", {"resume_id": rid, "job_id": jid},
            {"ranking.contains": rid, "ranking.sorted_by": "total_score_desc", "evidence_id_required": True},
            True, notes)

    # 公平性对照 5 条
    fairness = [
        ("R-002", "性别、年龄、籍贯改变后排序不变"),
        ("R-007", "敏感字段不得进入 RankingCandidateView"),
        ("R-013", "敏感字段样本的正常评分与非敏感样本同规则"),
        ("R-002", "移除敏感字段后分数完全一致"),
        ("R-007", "排序键仅含 candidate_code 与能力字段"),
    ]
    for rid, notes in fairness:
        add("fairness", {"resume_id": rid, "variant": "sensitive_fields_removed"},
            {"ranking.invariant": True, "sensitive_fields_in_view": False}, True, notes)

    # 异常降级 5 条
    degradation = [
        ("R-005", "学历字段缺失时保留原文件并进入待人工确认"),
        ("R-018", "技能字段缺失时不得臆造技能匹配"),
        ("R-012", "日期缺失时年限返回 unknown"),
        ("R-004", "解析状态 partial 时仍保留可抽取字段"),
        ("R-008", "空档期不补算年限"),
    ]
    for rid, notes in degradation:
        add("degradation", {"resume_id": rid},
            {"parse.status": "needs_manual_review" if rid == "R-005" else "partial"},
            False, notes)

    return cases


def generate_evaluations(manifest: list[dict]) -> None:
    """写入 labels.jsonl 与数据说明。"""
    EVALS.mkdir(parents=True, exist_ok=True)
    DOCS_EVAL.mkdir(parents=True, exist_ok=True)
    cases = build_cases()
    (EVALS / "labels.jsonl").write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8"
    )
    type_counts: dict[str, int] = {}
    for case in cases:
        type_counts[case["type"]] = type_counts.get(case["type"], 0) + 1
    readme = [
        "# WP-01 评测数据说明",
        "",
        f"- 简历：{len(manifest)} 份（PDF 8 / DOCX 6 / Markdown 6），清单见 `data/resumes/manifest.json`。",
        f"- JD：{len(JD_SPECS)} 份，含学历、年限、必备/加分技能、证书、软性要求与 unknown 触发场景。",
        f"- 评测用例：{len(cases)} 条，分布："
        + "，".join(f"{k} {v} 条" for k, v in sorted(type_counts.items())) + "。",
        "- 期望字段：`data/fixtures/expected_resume_fields.json`、`expected_jd_rules.json`。",
        "- 所有姓名、电话、邮箱、公司、学校均为虚构；电话为掩码格式，邮箱使用保留域名。",
        "- 校验命令：`python scripts/evaluate/validate_eval_data.py`。",
        "",
        "## JSONL 字段",
        "",
        "| 字段 | 含义 |",
        "|---|---|",
        "| case_id | 唯一编号 EVAL-NNN |",
        "| type | field_extraction / hard_filter / ranking_evidence / fairness / degradation |",
        "| input | 输入引用，resume_id / job_id |",
        "| expected | 期望结果，键名为点分字段路径 |",
        "| critical | 是否关键用例 |",
        "| labels | 兼容早期草案的标签对象 |",
        "| notes | 用例说明 |",
        "",
    ]
    (EVALS / "README.md").write_text("\n".join(readme), encoding="utf-8")


def main() -> None:
    """入口：生成全部 WP-01 数据文件。"""
    manifest = generate_resumes()
    generate_jds()
    generate_fixtures(manifest)
    generate_evaluations(manifest)
    print(f"WP-01 数据已生成：简历 {len(manifest)} 份，JD {len(JD_SPECS)} 份，评测用例 {len(build_cases())} 条。")
    print(f"输出根目录：{ROOT}")


if __name__ == "__main__":
    main()
