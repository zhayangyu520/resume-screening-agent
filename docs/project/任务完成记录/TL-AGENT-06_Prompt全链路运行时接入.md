# 任务完成记录：TL-AGENT-06 简历/JD Prompt 运行时版本接入

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：简历抽取与 JD 解析 Prompt 已接入运行时版本选择

## 1. 任务目标

把 Prompt 运行时版本配置从 Agent 路由/ReAct 扩展到简历抽取和 JD 解析：

1. 简历抽取使用配置选中的 `resume_extraction` Prompt；
2. JD 解析使用配置选中的 `jd_parse` Prompt；
3. 筛选任务快照和简历版本记录实际激活的 Prompt 版本；
4. 保持默认版本 `resume-extract-v1` / `jd-parse-v1` 行为不变；
5. 解决 Agent Prompt 包与简历/JD 服务的循环导入。

## 2. 完成内容

- `resume_extractor.py` 使用 `get_active_prompt("resume_extraction", settings.resume_prompt_version)`；
- `jd_parser.py` 使用 `get_active_prompt("jd_parse", settings.jd_prompt_version)`；
- `screening_runner.py` 的 `ResumeVersion.prompt_version` 使用当前激活版本；
- `screening_tasks.py` 的任务快照 `prompt_version` 与简历版本保持一致；
- `prompts/__init__.py` 移除 catalog 急切导入，改为通过 `get_active_prompt()` 懒注册；
- `test_jobs_tasks_db.py` 增加任务快照 Prompt 版本断言。

## 3. 测试结果

定向测试：

```text
ruff check app tests alembic
pytest -q tests/extraction/test_resume_extractor.py tests/jd/test_jd_parser.py tests/test_prompt_registry.py tests/test_screening_runner.py
33 passed in 7.76s
```

全量：

```text
ruff check app tests alembic && mypy ... && pytest -q
272 passed in 82.37s
```

类型检查：`Success: no issues found in 12 source files`。

## 4. 当前限制

1. 任务/简历版本记录的是当前激活 Prompt 版本，未保存 Prompt 哈希到数据库（已在注册表提供哈希函数）；
2. 尚未实现模型/Prompt 自动灰度与按比例分流；
3. 尚未执行真实 DeepSeek 冒烟；
4. 前端执行计划展示仍由前端工作包负责。

## 5. 下一步

- 等待组员提交 WP-13/14/15 数据与测试用例；
- 前端接入计划步骤与确认卡片展示；
- 增加 Prompt 版本评测对比报告；
- 真实 DeepSeek 小样本冒烟。
