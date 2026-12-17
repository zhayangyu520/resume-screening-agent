"""Agent 可调用的高层业务工具注册表，区分只读工具和需要人工确认的写操作。"""

from app.schemas.contracts import ToolDefinition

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

TOOLS_BY_NAME = {tool.name: tool for tool in TOOL_DEFINITIONS}
