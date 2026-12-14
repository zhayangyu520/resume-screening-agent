# 智能简历筛选与招聘助手

> 独立课程项目工作空间  
> 项目负责人/技术负责人：杨英杰  
> 当前阶段：工作包已认领、PRD v1.0 课程评审版完成、技术契约搭建中  
> GitHub：https://github.com/zhayangyu520/resume-screening-agent

## 项目定位

面向招聘人员的小型企业单租户智能筛选辅助系统：

- 解析 PDF、DOCX、Markdown 简历和岗位 JD；
- 执行可解释的硬性条件过滤与候选人排序；
- 使用 Agent + LangGraph 处理自然语言请求；
- 所有结论绑定原文证据；
- 支持人工复核、公平性约束和全流程审计。

## 技术栈

- Python 3.11 + FastAPI + Pydantic v2
- LangGraph + OpenAI-compatible API
- MySQL 8.0 + SQLAlchemy 2 + Alembic
- Redis + Celery
- MinIO
- React 18 + TypeScript + Vite + Ant Design 5
- Docker Compose

## 文档目录

- `docs/plan/`：项目方案、架构和 PPT 生成输入。
- `docs/handoff/`：组员项目总体说明、认领规则和 12 个工作包任务书。
- `docs/prd/`：PRD v1.0 和技术附录。`r`n- `deliverables/`：可提交的 Word/PDF PRD。
- `docs/architecture/`：后续架构图、API、数据库和 ADR。
- docs/project/：技术负责人任务和项目管理。
- docs/evaluation/：评测方案、标注说明和实测报告。
- dist/：发给组员或教师的压缩包。
- docs/handoff/GITHUB协作指南.md：GitHub Desktop、分支、PR 和协作规则。

## 当前约束

- 不虚构公司、实习、团队规模、真实用户量和上线事实。
- 项目按生产级设计，但个人项目表述必须真实。
- 作业小组成员：杨英杰、王鑫钰、张淑涵、杜旭娜、靳尧玮。
- 当前所有工作包为待认领状态。

## 下一步

1. 组员认领 WP-01 至 WP-12。
2. 更新工作包负责人和进度状态。
3. 冻结数据模型、API 和 Agent 工具协议。
4. 生成正式 Word/PDF PRD 和技术附录。
5. 初始化代码骨架并进入 12 天开发计划。
