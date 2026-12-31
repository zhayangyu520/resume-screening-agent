# WP-12 · 缺陷与复测记录

[测试计划](test_plan.md) · [用例](test_cases.md) · [验收矩阵](acceptance_matrix.md)

系统验收已于 2026-12-17 开始；以下保留构建期 BUG-001，并登记首轮本机真实浏览器（Edge）验收发现的页面、权限和跨会话缺陷。

## 登记规则

1. 每个独立问题分配一个连续编号（BUG-001 起）。同一原因影响多个用例时列出全部编号。记录首次失败的批次、提交号、角色、虚构样本编号、操作和证据。缺少环境或未开放接口先在用例中标为阻塞。
2. 建议分级为阻断、严重、一般、轻微。泄密、未确认写入、数据破坏或主流程不可继续时停止相关测试，立即向负责人报告。证据不得复制秘密值或真实个人信息。
3. 状态按待确认 → 已确认 → 修复中 → 待复测 → 已关闭流转。复测失败改为重新打开，保留原有记录。暂缓或无法复现须记录原因与决策人。

## 缺陷索引

| 缺陷 ID | 首次批次与版本 | 用例编号 | 严重程度 | 所属模块 | 影响范围 | 状态 | 负责人 / 修复人 | 验证结果 |
|---|---|---|---|---|---|---|---|---|
| BUG-001 | 2026-12-15 / 348aee1；2026-12-25 复核；2026-12-26 修复 | QA-042 前置检查 | 已缓解（原 1 critical、1 high、2 moderate；升级后 audit 0） | 前端依赖 | Vite 8.4.6 / React Router 7.18.8 / plugin-react 6.4.0 | 已关闭 | 杨英杰 | 2026-12-31 自动化与 [Edge 复测](../project/测试记录/2026-12-31_BUG001_Edge复测.md)通过 |
| BUG-002 | 2026-12-17 / 957e0c2 | QA-004 | 严重 | 岗位详情页 | 结构化 JD 的技能组全部显示为“无” | 已关闭 | 杨英杰 | 复测通过（d8d923e） |
| BUG-003 | 2026-12-17 / 957e0c2 | QA-001、QA-007、QA-020 | 严重 | 工作台/导航 | 最近任务、统计数字和筛选结果入口使用硬编码假任务，点击结果页报“筛选任务不存在” | 已关闭 | 杨英杰 | 复测通过（d8d923e） |
| BUG-004 | 2026-12-17 / 957e0c2 | QA-002、QA-025 | 严重 | 审计与管理页 | `/audit` 为硬编码假时间线，未调用真实 `/audit-logs`；recruiter 直接访问也能看到该页面 | 已关闭 | 杨英杰 | 复测通过（d8d923e） |
| BUG-005 | 2026-12-17 / 957e0c2 | QA-030、QA-032 | 一般 | 候选人详情页 | 面试题、评语、复核与审计历史页签仍显示“接口待后端接入”，与现有后端复核/面试接口不一致 | 已关闭 | 杨英杰 | 复测通过（d8d923e） |
| BUG-006 | 2026-12-17 / 957e0c2 | QA-030、QA-032 | 严重 | 面试/评语工作台 | 面试题与评语草稿已落库，但刷新或切换账号后页面不恢复草稿，审核人员无法接着审核 | 已关闭 | 杨英杰 | 复测通过（d8d923e） |
| BUG-007 | 2026-12-17 / 957e0c2 | QA-002、QA-032 | 一般 | 面试/评语工作台 | recruiter 能看到“审核通过/退回”按钮，点击后后端返回 403“当前账号无权执行此操作” | 已关闭 | 杨英杰 | 复测通过（d8d923e） |
| BUG-008 | 2026-12-17 / 957e0c2 | QA-027 | 一般 | 人工复核工作台 | “字段修正与补充说明”仍显示“通用复核动作的类型和字段结构尚未约定，暂不能提交”，P1 字段补录不可用 | 已关闭 | 杨英杰 | 复测通过（3ddfc09） |
| BUG-009 | 2026-12-17 / 957e0c2 | QA-008、QA-011、QA-013 | 严重 | 文件/证据 | P0 S5 原始文件下载能力缺失 | 已关闭 | 杨英杰 | 复测通过（f812e9e） |
| BUG-010 | 2026-12-17 / 957e0c2 | QA-007、QA-008 | 严重 | 筛选任务 | P0 S4 要求支持任务取消和失败文件重试；原实现只有创建/查询/结果，页面无取消/重试操作 | 已关闭 | 杨英杰 | 复测通过（96f4159） |
| BUG-011 | 2026-12-17 / 957e0c2 | QA-026 | 一般 | 结果导出 | 结果页明确提示后端暂无导出接口，CSV/JSON/PDF 导出入口不提供 | 已关闭 | 杨英杰 | 复测通过（f5094e3） |
| BUG-012 | 2026-12-17 / 0a15e1c | 顶部待办快捷入口 | 轻微 | 后台主布局 | 顶部“待办”按钮未绑定点击事件，点击无反应；徽标统计包含已解决项 | 已关闭 | 杨英杰 | 复测通过（Edge） |
| BUG-013 | 2026-12-17 / 0a15e1c | QA-002 | 一般 | 用户管理 | admin 没有独立用户管理页面，/admin 跳转 /audit，用户管理仅后端 API | 已关闭 | 杨英杰 | 复测通过（0a434fe） |
| BUG-014 | 2026-12-17 / 617d484 | 结果与候选人页面 | 一般 | 结果展示 | 结果页、候选人详情页、人工复核队列不显示 RESULT-xx，只能在面试工作台或 API 核对结果编号 | 已关闭 | 杨英杰 | Edge 复测通过（beecbfe/160dacf） |
| BUG-015 | 2026-12-17 / 617d484 | QA-035、Agent 写确认 | 严重 | Agent 上下文 | 显式 RESULT-xx 与旧上下文冲突时确认卡被隐藏；失败工具轨迹刷新后不显示真实缺参原因 | 已关闭 | 杨英杰 | Edge 复测通过（0bdeaca） |
| BUG-016 | 2026-12-31 / 356845b | 第三批 Agent 侧栏 | 一般 | Agent 意图路由 | 查询近期筛选任务误选 start_screening | 已关闭 | 杨英杰 | [只读查询及写确认回归通过](../project/任务完成记录/BUG-016_完成记录.md) |

### BUG-001 · 锁定依赖安装时出现审计告警

- 记录人靳尧玮。Windows，Node 24.15.0、npm 11.12.1。仓库外的干净 frontend 副本，沿用原始锁文件。
- 复现方式为在上述副本执行 `npm.cmd ci`，保留安装摘要。复现次数为本轮一次，审计库随时间变化。
- 预期为无未评估的高风险告警。实际安装退出码为 0，同时输出 `4 vulnerabilities (2 moderate, 2 high)`。见WP-12 阶段完成记录第 6 节。
- 交由技术负责人和 C 组确认影响范围及修复版本。D 组未更改依赖，未执行强制修复。修复后再安装、核对风险、重跑 lint 和 build 并记录修复提交。
- 2026-12-25 技术负责人复核：在 Node 22 / npm 10.9.9 容器中执行 `npm audit --package-lock-only --json`，当前输出 `4 vulnerabilities (2 moderate, 1 high, 1 critical)`。具体为 `vite <=6.4.5` critical（开发服务器网络暴露时可远程执行代码，并带 esbuild moderate）、`react-router <7.18.3` high（matchPath/matchRoutes ReDoS）以及 `react-router-dom` moderate。自动修复选项为 Vite 8 / React Router 7 主版本升级，不能直接作为无兼容性验证的补丁合并；本 PR #36 未修改 `package-lock.json`，保持 BUG-001 待确认。
- 2026-12-26 修复分支 `fix/bug-001-frontend-deps-20261226`：升级 `vite` 5.4.11 → 8.4.6、`@vitejs/plugin-react` 4.3.4 → 6.4.0、`react-router-dom` 6.28.0 → 7.18.8，并在 `package.json` 声明 Node `^20.19.0 || >=22.12.0`。Node 22 容器重新执行 `npm audit --package-lock-only --json` 为 0 vulnerabilities；`npm run lint`、`npm run build`（3141 modules）、前后端 63 项前端 Node 测试通过。因 React Router 与构建工具发生主版本升级，状态改为“待复测”，需在确认 `AppLayout.tsx` 后重建 frontend 容器并完成浏览器 smoke 再关闭。
- 2026-12-31 在 356845b 上两次完成 Edge 导航、刷新和侧栏复测。结合当日依赖审计和构建结果关闭 BUG-001。侧栏意图误判另记 BUG-016。

### BUG-002 · 岗位详情技能组显示为空

- 首次批次与版本：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-004。
- 前置条件：recruiter 登录，岗位 `JOB-FF620FE5` 的 `v1/v2` 结构化 JD 解析状态为 `success`。
- 预期结果：岗位详情页应显示分组 `G1 all_of Java、Spring Boot`、`G2 any_of MySQL、PostgreSQL` 等技能组及来源。
- 实际结果：页面显示 3 个“技能组”，每组均为 `必备(all_of)：无 任一(any_of)：无`；后端实际已解析出技能组。
- 影响范围：招聘人员无法在岗位详情页核对技能组硬性条件，影响 B1/B3 的页面验收。
- 初步原因：前端 `SkillRuleGroupView` 使用旧字段 `group_name/all_of/any_of`，后端契约返回 `group_id/operator/skills/weight`。
- 证据：`docs/demo/screenshots/2026-12-17-957e0c2-01/02-job-detail-skillgroups-bug.png`。
- 状态：已修复并关闭（d8d923e）；Edge 复测显示 G1、G2、PREF-1 及技能/权重正确展示。
- 复测证据：`docs/demo/screenshots/2026-12-17-d8d923e-02/fix-01-job-detail-skillgroups.png`。

### BUG-003 · 工作台和结果入口使用硬编码任务

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-001、QA-007、QA-020。
- 实际结果：
  - 工作台“最近任务”固定显示 `TASK-20261214-001`、`TASK-20261213-004`；
  - 工作台统计固定显示简历 20、主排序 12、待确认 3、不匹配 5；
  - 侧栏“筛选结果”固定跳转 `/results/TASK-20261214-001`，该任务在 MySQL 中不存在，页面报“筛选任务不存在”。
- 数据库实际任务包括 `TASK-D4BC8BD44B83`、`TASK-A39D423054BA`、`TASK-CE2C1327E4AE` 等，说明页面没有读取真实任务列表。
- 影响范围：招聘人员从工作台/导航无法进入真实结果页，工作台数字不能作为业务事实。
- 证据：`docs/demo/screenshots/2026-12-17-957e0c2-01/01-dashboard-recruiter.png`。
- 状态：已修复并关闭（d8d923e）；Edge 复测显示真实最近任务、真实统计和 `/results` 任务入口。
- 复测证据：`docs/demo/screenshots/2026-12-17-d8d923e-02/fix-02-dashboard-real.png`、`fix-03-results-index.png`。

### BUG-004 · 审计与管理页为硬编码假数据

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-002、QA-025。
- 实际结果：
  - 直接访问 `/audit` 显示固定文案：`TASK-20261214-001`、`deepseek-chat`、`20 份中 18 份成功`、`主排序 12、待确认 3、不匹配 5`；
  - `/admin` 直接重定向到 `/audit`；
  - recruiter 直接输入 `/audit` 也能打开该页面，没有被前端角色守卫拦截；
  - 真实审计 API `/api/v1/audit-logs` 已存在，且 reviewer 在复核抽屉的“任务审计历史”中可以看到真实事件。
- 影响范围：全流程审计验收不成立，且存在“假审计”误导风险。
- 证据：`docs/demo/screenshots/2026-12-17-957e0c2-01/05-audit-static-mock.png`。
- 状态：已修复并关闭（d8d923e）；Edge 复测显示真实 `/audit-logs` 表格，recruiter 直接访问 `/audit` 跳转 403。
- 复测证据：`docs/demo/screenshots/2026-12-17-d8d923e-02/fix-04-audit-real.png`。

### BUG-005 · 候选人详情页仍显示旧的后端待接入占位

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-030、QA-032。
- 实际结果：候选人详情页的“面试题”“评语”“复核与审计历史”页签分别显示“面试题接口待后端接入”“评语接口待后端接入”“复核与审计历史接口待后端接入”；但后端 WP-09-B 接口及独立 `/review`、`/interview` 页面已存在。
- 影响范围：用户从候选人详情进入时看不到真实数据，误以为后端尚未实现。
- 证据：`docs/demo/screenshots/2026-12-17-957e0c2-01/07-candidate-stale-placeholder.png`。
- 状态：已修复并关闭（d8d923e）；Edge 复测候选人详情页面试题、评语、审计页签均展示真实数据。
- 复测证据：`docs/demo/screenshots/2026-12-17-d8d923e-02/fix-05-candidate-interview-tab.png`。

### BUG-006 · 面试题和评语草稿无法跨会话恢复

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-030、QA-032。
- 实际结果：
  - 通过 recruiter 成功生成 6 道面试题和 1 条评语草稿，MySQL `interview_questions` 和 `review_comments` 均有记录；
  - 刷新页面并切换为 reviewer 后，`/interview` 显示“面试题 · 0 道”，评语区域为空，审核人员看不到 recruiter 创建的草稿。
- 影响范围：跨角色审核链路无法继续，评语审核通过/退回无法真实完成。
- 证据：`docs/demo/screenshots/2026-12-17-957e0c2-01/06-interview-drafts-lost.png`；数据库核查为 6 道题、COMMENT-1 草稿。
- 状态：已修复并关闭（d8d923e）；Edge 复测 reviewer 刷新后可看到 6 道题和评语草稿并完成审核，recruiter 创建的草稿在 recruiter 界面不再显示审核按钮。
- 复测证据：`docs/demo/screenshots/2026-12-17-d8d923e-02/fix-06-reviewer-restored-draft-res47.png`、`fix-07-interview-six-questions.png`、`fix-08-recruiter-draft-no-review-buttons.png`。

### BUG-007 · recruiter 看到评语审核按钮但后端拒绝

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-002、QA-032。
- 实际结果：recruiter 登录后，评语草稿显示“审核通过”“退回”按钮；点击“审核通过”并完成两次确认后，页面显示“当前账号无权执行此操作”。
- 影响范围：角色界面与后端权限不一致，容易让招聘人员误以为操作已授权。
- 状态：已修复并关闭（d8d923e）；Edge 复测 recruiter 界面和 reviewer 权限界面符合角色分工。
- 复测证据：`docs/demo/screenshots/2026-12-17-d8d923e-02/fix-08-recruiter-draft-no-review-buttons.png`。

### BUG-008 · 字段修正入口仍未接入（P1）

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-027。
- 原实际结果：复核详情抽屉的“字段修正与补充说明”区域显示“通用复核动作的类型和字段结构尚未约定，暂不能提交”，字段修正按钮不可用。
- 修复：提交 `5ff86e4` / `3ddfc09` 新增 `POST /screening-results/{result_id}/field-corrections` 与 `GET /screening-results/{result_id}/field-corrections`；补录字段采用白名单校验和 `expected_version_no` 乐观版本检查，复制旧解析 JSON 后生成新的 `ResumeVersion`，写入 `ResumeCorrection`、`ReviewAction(field_correction)` 与 `resume.field_corrected` 审计；旧任务结果仍绑定旧版本，后续新任务使用 `resume.current_version_no` 指向的新版本。
- 前端：复核抽屉替换“字段修正”占位，支持选择缺失字段、显示当前值、填写补录值、原因确认、补录历史展示，以及备注/请求复审动作；旧任务已有新版本时提示并禁用继续补录。
- 复测：Edge 审核员筛选 `TASK-CD3AF70654C3` 的 `missing_field` 队列项 `RESULT-55`（候选人 `CAND-FILE-FF91FE1EDB3B`），选择 `education.degree` 并填“本科”；第一次打开原因弹窗和最终确认弹窗均取消，刷新后仍为 v1 且无历史；再次填写原因并确认后，页面提示“已保存字段补录：education.degree，简历版本 v1 → v2；当前历史任务保持不变”，历史显示“未提供 → 本科、v1 → v2、reviewer、时间、原因”。
- API/数据库核对：旧任务详情仍为 `CAND-FILE-FF91FE1EDB3B:v1`、缺失字段 `education/certificates`、结果 `RESULT-55` 的 eligibility 与人工处置未变；`GET field-corrections` 返回 `CORR-1`（old null、new 本科、1→2、actor reviewer、原因与时间）；审计 `resume.field_corrected` 含 trace_id `TRC-A481D2F581CB46E6`、字段路径和 1→2，不写补录值/原因；复核队列状态变为 `in_review`。新建任务 `TASK-C6D47855789C` 完成后候选人详情使用 `v2`，教育经历含本科、缺失字段仅剩 `certificates`、解析状态 `partial`，旧任务仍为 v1。
- 证据：`docs/demo/screenshots/2026-12-17-3ddfc09-06/`；测试记录 T-20261217-09。
- 状态：已修复并关闭（`3ddfc09`）。

### BUG-009 · 原始文件下载接口缺失（P0 S5）

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-008、QA-011、QA-013。
- 实际结果：候选人详情页原文证据区域明确提示“当前没有原始文件下载接口”；后端文件路由只有 `POST /files/upload` 与 `GET /files/{file_code}` 元数据查询，没有返回 MinIO 原件的下载接口。QA-049 也明确“元数据查询不能证明原件可下载”。
- 影响范围：P0 S5“解析失败仍可下载原文件”不能验收，错误文件的复核/补录链路缺少原件入口。
- 状态：已修复并关闭（f812e9e）；新增带登录校验的 `/files/{file_code}/download` 与 `/candidates/{candidate_code}/source-file`，读取 MinIO、校验大小和 SHA256、写 `file.downloaded` 审计；候选人详情页已增加“下载原始简历”。
- 复测：Edge 点击下载得到 `R-001.pdf`，5631 字节，SHA256 `d53cb95385a01e0607ecbccd7bf4e5299c8c6aff662acac0e7de1b182b15bd0d` 与源文件一致；审计表产生 `file.downloaded`；证据截图 `docs/demo/screenshots/2026-12-17-f812e9e-03/fix-10-original-download.png`。

### BUG-010 · 任务取消和失败文件重试未实现（P0 S4）

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-007、QA-008。
- 实际结果：后端 `tasks.py` 仅提供创建、查询、结果接口；TaskPage 仅支持状态轮询、手动刷新和查看结果，没有取消任务、单文件重试或失败文件列表入口。
- 影响范围：P0 S4 的取消和失败重试不能验收；本次上传的坏文件在客户端即被拒绝，无法验证入库后部分失败重试。
- 修复：提交 `96f4159` 新增任务取消接口（幂等、终态校验、审计事件）、失败文件重试接口（仅选择解析失败的 ResumeVersion 重新执行，保留成功结果 ID 和人工处置）、Worker 的 `retry_failed_only` 执行分支、Celery 派发参数传递，以及任务详情页“取消任务 / 重试失败文件”按钮和二次确认。
- 复测（取消）：Edge 真实停止 Worker 后打开排队任务 `TASK-1E42DB75D1EC`，点击“取消任务”并二次确认，页面变为“已取消”；随后恢复 Worker，API 仍为 `cancelled`、结果数为 0；审计写入 `screening_task.cancelled`，含 trace_id 与 `previous_status=queued`。
- 复测（重试）：批次 `BATCH-B3ABCA558DDE` 同时上传有效 `R-015.md` 和通过文件头校验的坏 PDF，创建 `TASK-6879D82D806A` 得到 `completed_with_errors`：成功项 `RESULT-50`、失败项 `RESULT-51`（`review_required`）。将 `RESULT-50` 人工处置设为 `on_hold`；在仍为损坏文件时通过 Edge 点击“重试失败文件”，任务重新排队并回到 `completed_with_errors`，两个结果 ID 与 `on_hold` 均保持不变；用测试夹具将 MinIO 对象替换成合法 PDF 后再次点击重试，任务变为 `completed`，`RESULT-50` 仍为 `on_hold`，`RESULT-51` 重算为 `eligible` 且有分数与 15 条证据；审计包含两次 `screening_task.retry_requested` 和最终 `screening_task.completed`。
- 证据：`docs/demo/screenshots/2026-12-17-96f4159-04/`（取消前、取消确认、取消完成、重试入口、重试确认、重试排队、再次失败、修复后确认、修复后完成）。
- 状态：已修复并关闭（`96f4159`）。

### BUG-014 · 业务页面不显示筛选结果编号

- 首次发现：2026-12-17，杨英杰在 Edge 验收 `RESULT-82` / `TASK-CEE404289405` 时发现：结果编号只在“面试工作台”查询任务后的“筛选结果”列出现。
- 预期结果：筛选结果页、候选人详情页和人工复核队列至少应有一处直接展示 `RESULT-xx`，让招聘人员能够确认结果编号与 `TASK-xx`、`CAND-xx` 的对应关系。
- 实际结果：筛选结果页保留 `rowKey=result_id`，但未定义该列；候选人详情页总览和复核队列也未展示 `result_id`。用户只能回面试工作台或调用 API 核对。
- 影响范围：不影响后端数据正确性，但影响结果追溯、人工复核操作和课堂演示中的对象标识一致性。
- 修复：提交 `160dacf` 在三个前端页面补齐 `result_id` 展示，其中候选人详情同时展示 `task_id`；不修改后端契约和数据库。
- 自动化：前端 lint、build 与 51 项单测通过，见 T-20261217-15。
- 状态：已修复并关闭（Edge 复测通过，见 T-20261217-18）。
- 补充：用户进一步要求结果列表显示对应岗位 JD；提交 `beecbfe` 为任务详情返回 `job_code/job_title/job_version_no`，并在结果页、候选人详情、面试工作台显示，测试记录见 T-20261217-16。
- 后续：Agent 上下文自动关联 `task_id + candidate_code + result_id` 以及确认卡上下文冲突隐藏问题另行处理。

### BUG-015 · RESULT-xx 上下文冲突隐藏确认卡且失败轨迹原因不准确

- 首次发现：2026-12-17，杨英杰在 Edge 使用 `RESULT-82` 进行 R3/面试题确认时，线程仍残留旧候选人 `CAND-FILE-D04AB5E9773F`，前端确认卡因上下文校验隐藏；此前生成面试题缺少 `task_id` 的失败轨迹刷新后显示通用“该操作属于写操作，需要人工明确确认”，与真实原因不一致。
- 预期结果：明确写出的 `RESULT-xx` 应以结果编号为唯一入口，后端反查并同步其 `task_id` 与 `candidate_code`；确认卡应正常展示；工具失败轨迹刷新后必须保留真实错误。
- 修复：提交 `0bdeaca` 增加 `result_id` 上下文，`_merge_context` 按结果反查任务/候选人，Graph 读取上下文的 `result_id`，前端 URL/消息上下文同步并在确认卡以结果编号消歧；`_mark_confirmation_unavailable` 持久化真实失败消息。
- 自动化：后端全量 191 项、评测 17 项、前端 54 项通过；真实接口验证见 T-20261217-17。
- 状态：已修复并关闭（Edge 复测通过，见 T-20261217-18）。
- 证据：T-20261217-17；真实 API 返回 `RESULT-82 / TASK-CEE404289405 / CAND-FILE-612EBF11F8F7`，失败轨迹包含“缺少任务编号 TASK-xxxx”。

### BUG-013 · 管理员缺少独立用户管理页面

- 首次发现：2026-12-17，admin 菜单只有“审计与管理”，访问 `/admin` 跳转 `/audit`，无法在页面管理用户。
- 影响：管理员用户管理只能通过 API，课程演示和前端完整度不足；recruiter/reviewer 权限边界无法在页面直观展示。
- 修复：提交 `0a434fe` 将 `/admin` 替换为真实用户管理页，支持用户列表、新建用户、修改角色、启用/停用、二次确认；admin 菜单新增“用户管理”，`/audit` 继续作为审计页；后端新增自我保护与至少一个启用管理员保护。
- 复测：Edge admin 首页可见用户管理列表；新建 `ui_demo_reviewer`，改为审核人员并二次确认停用成功；停用账号登录返回 401；API 拒绝 admin 降级/停用自己（409）；审计产生 `user.created`、`user.role_changed`、`user.status_changed`；recruiter/reviewer 访问 `/users` 返回 403。
- 证据：`docs/demo/screenshots/2026-12-17-0a434fe-07/`；测试记录 T-20261217-12。
- 状态：已修复并关闭（`0a434fe`）。

### BUG-012 · 顶部待办按钮无跳转且计数包含已解决项

- 首次发现：2026-12-17，recruiter 在业务页面顶部点击“待办”无反应。
- 原因：`AppLayout` 中 `reviewCountQuery` 调用 `/review-queue` 未带状态筛选，统计全部队列 total；按钮未绑定 `onClick`。
- 修复：按钮点击后跳转 `/review`；徽标改为 `status=open` 与 `status=in_review` 数量之和；前端 lint/build 通过。
- 复测：Edge 登录 recruiter 后显示待办数字 43（open 41 + in_review 2），点击后 URL 为 `/review`，页面显示“人工复核工作台”和“复核队列”。
- 状态：已修复并关闭。

### BUG-011 · 结果导出接口未实现

- 首次批次：`2026-12-17-957e0c2-01`，Edge，`LLM_MODE=mock`。
- 对应用例：QA-026。
- 原实际结果：结果页明确显示“后端暂无导出接口，导出入口暂不提供”；没有 CSV/JSON/PDF 导出入口或对应的后端路由。
- 修复：提交 `f5094e3` 新增 `GET /screening-tasks/{task_id}/export.csv`、`/export.json`、`/report.pdf`；后端按任务快照与数据库结果生成文件，CSV 带 UTF-8 BOM，JSON 含完整结果和证据，PDF 使用 PyMuPDF 内置中文字体并支持多页；不读取 `resume_sensitive`；每次导出写入 `screening_task.exported` 审计，记录 actor、格式、行数、文件名、trace_id 和输出 SHA256。
- 前端：结果页增加“导出 CSV / 导出 JSON / 导出 PDF”按钮，复用 Blob 下载与延迟释放逻辑，显示下载文件名和失败提示。
- 复测：Edge 打开 20 人任务 `TASK-454FF9B71151`，页面可见三个导出按钮；点击后实际下载 CSV（12837 字节）、JSON（156804 字节）、PDF（87845 字节）。脚本比对：CSV 20 行、JSON 20 项、PDF 2 页且含全部 20 个候选人编号；顺序、状态、人工处置、分项分、证据数量和任务快照与 `/results`、`/screening-tasks/{id}` 接口一致；三种格式均不含敏感字段。审计得到 4 条 `screening_task.exported` 事件（CSV 重复点击 1 次），覆盖 csv/json/pdf，输出哈希与下载文件一致。
- 证据：`docs/demo/screenshots/2026-12-17-f5094e3-05/`；测试记录 T-20261217-08。
- 状态：已修复并关闭（`f5094e3`）。

## 逐项详情模板

复制下表，以缺陷 ID 和可观察到的现象命名小节。首次记录不被复测覆盖。

| 字段 | 填写内容 |
|---|---|
| 发现时间、记录人、环境 | 待填 |
| 前置条件、角色、数据与任务版本 | 待填 |
| 最短复现步骤与出现频率 | 待填 |
| 预期结果及依据 | 待填 |
| 实际结果、错误码、脱敏证据路径 | 待填 |
| 影响范围及临时处理 | 待填 |
| 修复人、对应 Issue、修复提交 | 待填 |

## 复测流水

每次复测追加一行，复测原用例后再检查相邻流程。同步更新缺陷索引、用例结果和验收矩阵。

| 缺陷 ID | 日期与复测人 | 批次与修复版本 | 原用例及回归范围 | 实际观察 | 验证结果 | 新证据路径 | 后续状态 |
|---|---|---|---|---|---|---|---|
| BUG-002 | 2026-12-17 / 杨英杰 | 2026-12-17-d8d923e-02 / `d8d923e` | QA-004 | JOB-FF620FE5 岗位详情显示 G1/G2/PREF-1、operator、skills 与 weight | 通过 | `docs/demo/screenshots/2026-12-17-d8d923e-02/fix-01-job-detail-skillgroups.png` | 已关闭 |
| BUG-003 | 2026-12-17 / 杨英杰 | 2026-12-17-d8d923e-02 / `d8d923e` | QA-001、QA-007、QA-020 | 工作台显示最近真实任务与统计；/results 可进入真实任务结果 | 通过 | `docs/demo/screenshots/2026-12-17-d8d923e-02/fix-02-dashboard-real.png、fix-03-results-index.png` | 已关闭 |
| BUG-004 | 2026-12-17 / 杨英杰 | 2026-12-17-d8d923e-02 / `d8d923e` | QA-002、QA-025 | admin 看到真实审计事件；recruiter 访问 /audit 跳转到 /403 | 通过 | `docs/demo/screenshots/2026-12-17-d8d923e-02/fix-04-audit-real.png` | 已关闭 |
| BUG-005 | 2026-12-17 / 杨英杰 | 2026-12-17-d8d923e-02 / `d8d923e` | QA-030、QA-032 | 候选人详情页签显示 6 道面试题、COMMENT-1 和真实审计事件 | 通过 | `docs/demo/screenshots/2026-12-17-d8d923e-02/fix-05-candidate-interview-tab.png` | 已关闭 |
| BUG-006 | 2026-12-17 / 杨英杰 | 2026-12-17-d8d923e-02 / `d8d923e` | QA-030、QA-032 | reviewer 跨会话看到面试题/评语草稿；admin 审核通过 COMMENT-1 成功 | 通过 | `docs/demo/screenshots/2026-12-17-d8d923e-02/fix-06-reviewer-restored-draft-res47.png、fix-07-interview-six-questions.png` | 已关闭 |
| BUG-007 | 2026-12-17 / 杨英杰 | 2026-12-17-d8d923e-02 / `d8d923e` | QA-002、QA-032 | recruiter 创建草稿后只见提示，不显示审核按钮；reviewer 可见审核按钮 | 通过 | `docs/demo/screenshots/2026-12-17-d8d923e-02/fix-08-recruiter-draft-no-review-buttons.png` | 已关闭 |
| BUG-009 | 2026-12-17 / 杨英杰 | 2026-12-17-f812e9e-03 / `f812e9e` | QA-008、QA-011、QA-013 | 原件下载返回 200，浏览器下载文件与源文件 SHA256 一致，并写入 `file.downloaded` 审计 | 通过 | `docs/demo/screenshots/2026-12-17-f812e9e-03/fix-10-original-download.png` | 已关闭 |
| BUG-010 | 2026-12-17 / 杨英杰 | 2026-12-17-96f4159-04 / `96f4159` | QA-007、QA-008 | 排队任务在 Edge 二次确认后取消并写审计且 Worker 恢复后不落结果；坏文件重试保留成功结果 ID/人工处置，修复对象后重试任务由 `completed_with_errors` 变为 `completed` | 通过 | `docs/demo/screenshots/2026-12-17-96f4159-04/` | 已关闭 |
| BUG-011 | 2026-12-17 / 杨英杰 | 2026-12-17-f5094e3-05 / `f5094e3` | QA-026 | Edge 下载 CSV/JSON/PDF；20 行结果与 API 一致，PDF 2 页含 20 个编号；三类导出均有审计与输出哈希 | 通过 | `docs/demo/screenshots/2026-12-17-f5094e3-05/` | 已关闭 |
| BUG-008 | 2026-12-17 / 杨英杰 | 2026-12-17-3ddfc09-06 / `3ddfc09` | QA-027 | Edge 补录 education.degree，取消无变更，确认生成 v2 并显示历史；旧任务仍 v1，新任务使用 v2；审计、复核动作、修正记录齐全 | 通过 | `docs/demo/screenshots/2026-12-17-3ddfc09-06/` | 已关闭 |
| BUG-012 | 2026-12-17 / 杨英杰 | Edge | 顶部待办按钮 | recruiter 顶部待办显示 43（open 41 + in_review 2），点击进入 /review 人工复核工作台 | 通过 | 本次 Edge 实测 | 已关闭 |
| BUG-013 | 2026-12-17 / 杨英杰 | 2026-12-17-0a434fe-07 / `0a434fe` | QA-002 | admin /admin 用户管理页可新建、改角色、停用用户；自我保护 409，禁用登录 401，审计事件齐全，非管理员 403 | 通过 | `docs/demo/screenshots/2026-12-17-0a434fe-07/` | 已关闭 |
| BUG-014 | 2026-12-17 / 杨英杰 | Edge / `a7d32f4` | 结果页、候选人详情、复核队列与面试工作台 | 页面显示结果编号和岗位/JD版本，用户反馈“正常” | 通过 | T-20261217-18 | 已关闭 |
| BUG-015 | 2026-12-17 / 杨英杰 | Edge / `a7d32f4` | RESULT-82 上下文、R3 确认和 6 道面试题 | RESULT-82 自动关联任务/候选人，确认卡片正常显示，用户反馈“正常” | 通过 | T-20261217-18 | 已关闭 |

### BUG-016 · 近期任务查询误选发起筛选工具

- 2026-12-31，356845b，Edge 159，mock，招聘人员。两次独立会话均复现。
- 打开面试工作台，未选择岗位、任务或候选人，打开 Agent 并发送「最近有哪些筛选任务？」。
- 预期查询任务列表，若缺乏查询能力则澄清范围。实际轨迹显示 start_screening 失败，提示写操作需要人工确认且缺少岗位编号。界面显示未执行，未独立比对数据库。
- 同一会话改问「最近一个任务」可返回任务状态与进度。详见[截图](../demo/screenshots/2026-12-31-356845b/06-agent.png)。
- 排查线索为 backend/app/agent/graph.py 对「筛选」的写意图加分规则。修复后应回归原问句、任务进度查询和明确要求发起筛选的请求，后者仍须确认。
- 2026-12-31 复测通过。原问句调用 list_recent_tasks，返回的五条记录与工作台一致。主动发起请求仍返回确认卡。见[复测截图](../demo/screenshots/2026-12-31-bug016/recent-tasks.png)。
