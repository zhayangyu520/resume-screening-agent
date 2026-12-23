# 任务完成记录：TL-AGENT-05 Prompt 运行时版本配置与回滚基础

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：Prompt 运行时版本选择和未知版本回退完成

## 1. 任务目标

在 Prompt 注册表基础上增加运行时版本选择和回滚能力：

1. 通过环境配置选择当前 Prompt 版本；
2. Agent 路由使用配置版本，并把实际版本写入分类结果；
3. 有限 ReAct 决策和回答组织使用配置版本；
4. 配置版本不存在时安全回退最新已注册版本；
5. 不修改业务代码即可通过配置回滚旧版本。

## 2. 完成内容

- `Settings` 增加：
  - `RESUME_PROMPT_VERSION`
  - `JD_PROMPT_VERSION`
  - `AGENT_ROUTER_PROMPT_VERSION`
  - `AGENT_PLANNER_PROMPT_VERSION`
  - `AGENT_REACT_PROMPT_VERSION`
  - `AGENT_ANSWER_PROMPT_VERSION`
- `.env.example` 与 `docker-compose.yml` 同步配置；
- `registry.py` 增加 `get_active_prompt(prompt_id, configured_version)`：
  - 配置版本存在时使用配置版本；
  - 配置版本不存在时回退最新已注册版本；
- `intent_router.py` 的 LLM 路由使用配置选中的 `agent_router` Prompt；
- `graph.classify_intent` 返回实际生效的 `routing_prompt_version`；
- `react_loop.py` 的 real 模式 ReAct 决策和回答组织使用配置版本。

## 3. 测试结果

定向测试：

```text
ruff check app tests alembic
pytest -q tests/test_prompt_registry.py tests/test_intent_router.py tests/test_agent_graph.py tests/test_agent_react_loop.py tests/test_agent_plan_execution.py tests/test_agent_api.py::test_agent_plan_write_step_creates_plan_bound_confirmation
53 passed in 7.48s
```

全量测试：

```text
ruff check app tests alembic && mypy ... && pytest -q
272 passed in 82.13s
```

评测基础设施：

```text
20 passed in 3.39s
```

类型检查：`Success: no issues found in 11 source files`。

## 4. 当前限制

1. 简历抽取和 JD 解析代码仍使用原版本常量，尚未改为运行时选择（但其版本已注册进 Prompt 目录）；
2. 运行时使用环境配置切换，尚未实现按用户/比例的灰度发布；
3. 版本切换后仍需运行固定评测集，当前没有自动审批门禁；
4. 真实 DeepSeek ReAct 冒烟尚未执行。

## 5. 下一步

- 前端展示计划步骤/ReAct 步骤和等待确认状态；
- 将简历抽取/JD 解析 Prompt 接入运行时选择；
- 增加 Prompt 变更评测对比报告模板；
- 执行真实 DeepSeek 小样本冒烟。
