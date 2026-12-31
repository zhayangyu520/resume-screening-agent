"""Agent 可调用高层业务工具的注册表和参数白名单。

职责：
- 只向 Agent 暴露任务级业务语义，不暴露数据库 CRUD 或任意 SQL；
- 用 read_only/requires_confirmation 标记只读查询和人工确认写操作；
- 给每个工具定义 JSON Schema 参数范围，供参数校验和前端展示使用；
- 按固定顺序注册工具，并用 TOOLS_BY_NAME 提供安全白名单查询。

上游调用方：executors 工具执行器、planner、plan_validator、工具评测和测试。
下游依赖：app.schemas.contracts.ToolDefinition。
"""

from app.schemas.contracts import ToolDefinition

# 工具清单是 Agent 能力边界：新增工具必须同步 executor、plan validator 和评测集。
TOOL_DEFINITIONS = [
    ToolDefinition(
        name="search_jobs",
        description="按关键词搜索岗位摘要",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {
                "keyword": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
        },
    ),
    ToolDefinition(
        name="get_job",
        description="按岗位编码读取岗位详情和最新 JD 解析结果",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
    ),
    ToolDefinition(
        name="list_recent_tasks",
        description="按创建顺序倒序列出最近五个筛选任务的编号、状态和进度",
        read_only=True,
        requires_confirmation=False,
        input_schema={"type": "object", "properties": {}},
    ),
    ToolDefinition(
        name="get_task_status",
        description="读取筛选任务状态和版本快照",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    ),
    ToolDefinition(
        name="get_rankings",
        description="读取筛选任务排名结果",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["task_id"],
        },
    ),
    ToolDefinition(
        name="get_candidate_detail",
        description="读取候选人安全详情，不返回联系方式和敏感字段",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {
                "candidate_code": {"type": "string"},
                "task_id": {"type": "string"},
            },
            "required": ["candidate_code"],
        },
    ),
    ToolDefinition(
        name="explain_candidate",
        description="基于结果、理由和证据解释候选人匹配情况",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {
                "candidate_code": {"type": "string"},
                "task_id": {"type": "string"},
            },
            "required": ["candidate_code"],
        },
    ),
    ToolDefinition(
        name="compare_candidates",
        description="比较同一任务或当前上下文中的候选人结果",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "candidate_codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 5,
                },
            },
        },
    ),
    # 从这里开始是需要人工确认的写工具；它们不能与只读工具同等自动执行。
    ToolDefinition(
        name="start_screening",
        description="创建筛选任务",
        read_only=False,
        requires_confirmation=True,
        input_schema={
            "type": "object",
            "properties": {
                "job_code": {"type": "string"},
                "batch_code": {"type": "string"},
                "job_version_no": {"type": "integer", "minimum": 1},
                "weight_profile_id": {"type": "string"},
            },
        },
    ),
    ToolDefinition(
        name="resolve_unknown",
        description="人工确认 unknown 硬性条件",
        read_only=False,
        requires_confirmation=True,
        input_schema={
            "type": "object",
            "properties": {
                "result_id": {"type": "string"},
                "task_id": {"type": "string"},
                "candidate_code": {"type": "string"},
                "rule_id": {"type": "string"},
                "decision": {"type": "string", "enum": ["pass", "fail"]},
                "reason": {"type": "string", "maxLength": 1000},
            },
            "required": ["rule_id", "decision"],
        },
    ),
    ToolDefinition(
        name="manual_reorder",
        description="人工调整候选人顺序",
        read_only=False,
        requires_confirmation=True,
        input_schema={"type": "object"},
    ),
    ToolDefinition(
        name="generate_interview_questions",
        description="生成并保存面试题草稿",
        read_only=False,
        requires_confirmation=True,
        input_schema={
            "type": "object",
            "properties": {
                "result_id": {"type": "string"},
                "task_id": {"type": "string"},
                "candidate_code": {"type": "string"},
                "mode": {"type": "string", "enum": ["generate_all"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 10},
            },
        },
    ),
    ToolDefinition(
        name="generate_comment_draft",
        description="生成评语草稿",
        read_only=False,
        requires_confirmation=True,
        input_schema={
            "type": "object",
            "properties": {
                "result_id": {"type": "string"},
                "task_id": {"type": "string"},
                "candidate_code": {"type": "string"},
                "draft_text": {"type": "string", "maxLength": 1000},
            },
        },
    ),
    ToolDefinition(
        name="get_audit_log",
        description="查询脱敏审计记录，仅审核人员和管理员可用",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 50},
            },
        },
    ),
]

# 名称到定义的映射用于执行前查白名单；未知工具名会被统一拒绝。
TOOLS_BY_NAME = {tool.name: tool for tool in TOOL_DEFINITIONS}
