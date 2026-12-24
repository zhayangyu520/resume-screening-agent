# Agent 计划与有限 ReAct 前端展示 · 完成记录

> 分支：`feat/frontend-agent-plan-timeline`（从最新 `main` 创建）
> PR：https://github.com/zhayangyu520/resume-screening-agent/pull/36（已创建，等待 Review）
> 范围：仅 `frontend/`，未修改后端、数据库、Agent 图或确认令牌逻辑
> 对应任务说明：`2026-12-23_张淑涵_Agent计划与ReAct前端任务说明.md`

## 目标

在 Agent 抽屉中展示后端已合并的多意图计划与有限 ReAct 执行时间线：执行模式、计划步骤列表、每步状态/耗时/重试/错误码/摘要/证据、等待人工确认步骤与确认卡片的 `plan_id`/`step_id`，不展示堆栈、SQL、内部路径或敏感信息，保持旧响应兼容。

## 修改文件

| 文件 | 作用 |
|---|---|
| `frontend/src/api/types.ts` | 新增 `AgentMode`/`PlanStatus`/`PlanStepStatus`/`AgentPlanStep`/`AgentPlan`；扩展 `AgentResponse`（mode/plan/plan_status/trace_id/stop_reason）、`PendingConfirmation`（plan_id/step_id）、`AgentThreadDetail`（latest_plan）、`AgentConfirmationHistoryItem`（plan_id/step_id） |
| `frontend/src/api/sse.ts` | `AgentEventType` 与 `KNOWN_EVENTS` 增加 9 个计划事件 |
| `frontend/src/features/agent/plan.ts`（新增） | 纯函数 `mergePlan` 与状态/模式文案映射；按 `plan_id + step_id` 幂等合并，状态不回退，所有展示字段经 `redact`，丢弃 `arguments`/`bindings` |
| `frontend/src/features/agent/PlanTimeline.tsx`（新增） | `ModeBadge`（仅非 single 显示强调标记）与 `PlanTimeline`（步骤时间线） |
| `frontend/src/features/agent/events.ts` | `History` 增加 `latest_plan`/`mode`；`mergeEvent` 统一合并计划事件、`agent_message` 携带的 plan 与确认卡片 `plan_id`/`step_id` |
| `frontend/src/features/agent/useAgentStream.ts` | `visible()` 优先用 `detail.latest_plan` 恢复最近计划状态 |
| `frontend/src/features/agent/ConfirmationCard.tsx` | 展示 `plan_id`、`step_id`（若存在） |
| `frontend/src/features/agent/AgentDrawer.tsx` | 集成 `ModeBadge` 与 `PlanTimeline`，保持现有确认流程 |
| `frontend/src/features/agent/drawer.css` | 模式标记与步骤时间线样式（按状态配色、skipped 删除线） |
| `frontend/src/features/agent/plan.test.mjs`（新增） | 8 个测试用例，覆盖任务书 6.1 的 7 条要求及快照恢复 |
| `frontend/tsconfig.app.json` | 允许 `.ts` 扩展名导入，兼容 `node --test` 直接执行 TS |

## 真实测试命令与结果

```text
node --test src/features/agent/*.test.mjs
# tests 47 / pass 47 / fail 0 / exit 0
# 其中新增 plan.test.mjs 8 个用例全部通过

npm run lint   # tsc --noEmit，退出码 0
npm run build  # tsc -b && vite build，退出码 0
# ✓ 3192 modules transformed，dist/assets/index-BiWt8rFK.js 1,416.71 kB（含 chunk>500kB 非阻断既有警告）
```

安全自检：新增/修改文件无 `console.log`、`localStorage`、`Traceback`、`SELECT *`、密钥或演示账号硬编码；`plan.ts` 在合并阶段即丢弃 `arguments`，失败步骤仅展示脱敏后的 `result_summary` 与安全错误码。

## 验收对照（静态/单元测试层面）

1. 无 `mode/plan` 旧响应：`mergePlan` 返回 null，`mergeEvent` 保持原行为 —— 通过
2. `plan_created` 显示步骤 —— 通过
3. 步骤 started → completed 状态、耗时、重试、证据更新 —— 通过
4. 步骤 failed 展示安全摘要，堆栈/SQL/敏感参数被隐藏 —— 通过
5. `waiting_confirmation` 计划与步骤状态更新、确认卡片带 `plan_id`/`step_id` —— 通过
6. 确认后步骤状态更新为 success —— 通过
7. 重复事件幂等、状态不回退 —— 通过

## 未完成 / 需联调

- 任务书 6.2 的 Agent 抽屉端到端人工验证（单意图、`查看任务状态并查看排名` 两步计划、`查看排名并为第一名生成面试题` 等待确认、不自动执行写操作、页面刷新恢复、控制台无技术异常文本）需在后端 + 浏览器联调环境执行，未伪造通过。
- PR #36 已创建，待技术负责人 Review。

## Commit

- `a69189e` 新增(Agent)：展示多意图计划与有限ReAct执行时间线
