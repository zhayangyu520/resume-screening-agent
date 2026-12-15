# 技术负责人任务清单

> 负责人：杨英杰  
> 状态：进行中  
> 说明：本清单不计入 A/B/C/D 四个组员工作包，但属于项目核心交付和最终质量责任。

## 1. 工作范围

| 编号 | 任务 | 主要产出 | 依赖 |
|---|---|---|---|
| TL-01 | 产品需求、PRD 和技术附录 | PRD v0.1、最终 Word/PDF | 组员分工确认 |
| TL-02 | 总体架构和共享 Schema | 架构图、`ParsedDocument`、`ResumeParsed`、`ParsedJD`、`Evidence`、`RankingCandidateView`、`ScreeningResult`、`ToolResult` | 无 |
| TL-03 | 仓库、目录、API 和接口冻结 | OpenAPI 草案、目录规范、mock 数据、测试命令 | TL-02 |
| TL-04 | 认证、RBAC、文件上传和任务基础 | JWT、角色权限、MinIO 上传、任务状态 | TL-02 |
| TL-05 | Agent 与工具协议 | Agent Graph、工具注册、确认令牌、上下文管理 | TL-02/TL-03 |
| TL-06 | LangGraph 业务子图 | Screening、Explanation、Interview、Review 子图 | TL-03/TL-05 |
| TL-07 | Redis + Celery + MinIO | 异步任务、重试、幂等、文件存储 | TL-04 |
| TL-08 | 全链路集成 | 后端、前端、Agent、评测联调 | A/B/C/D 工作包 |
| TL-09 | 安全、公平和审计 | 字段白名单、反事实测试、审计闭环 | TL-04/TL-06 |
| TL-10 | 部署和可观测性 | Docker Compose、日志、Trace、性能统计 | TL-07/TL-08 |
| TL-11 | 评测和交付 | 真实评测、Word/PDF、演示视频、答辩 | A/B/C/D 工作包 |
| TL-12 | 未完成任务兜底 | 重拆、接管、修复和合并 | 各工作包状态 |

## 2. 当前优先顺序

```text
TL-02 共享 Schema
  ↓
TL-03 API / mock / 项目骨架
  ↓
TL-04 认证、文件、任务基础
  ↓
TL-05 Agent / 工具协议
  ↓
TL-06 业务子图
  ↓
TL-08 全链路集成
  ↓
TL-09 安全与公平
  ↓
TL-10 部署与可观测
  ↓
TL-11 评测与交付
```

TL-12 始终保留，随时接管无人认领或无法完成的内容。

## 3. 与其他组的边界

- A 组负责数据和规则逻辑，技术负责人负责共享接口、任务快照和最终集成。
- B 组负责解析和抽取实现，技术负责人负责模型网关、证据校验和主链路接入。
- C 组负责前端主要页面，技术负责人负责 API、权限和最终联调。
- D 组负责复核/Agent UI 和 QA，技术负责人负责 Agent 后端、SSE 事件和最终验收。
- 所有共享 Schema、共享目录、数据库迁移和 main 分支合并由技术负责人最终确认。

## 4. 完成标准

- 共享契约冻结并有样例；
- 项目可通过 Docker Compose 启动；
- 主链路能够从上传简历走到导出报告；
- Agent 写操作有确认和审计；
- 敏感字段不进入排序；
- 评测数据可复现；
- PRD、技术附录和演示材料完整。

## 5. 当前完成进度

- TL-02 共享 Schema：阶段完成；
- TL-03 项目骨架与一键启动：阶段完成；
- TL-04-01 MySQL 数据模型与初始迁移：已完成；
- 下一步：TL-04-02 认证与 RBAC。
