"""Agent 可调用的高层业务工具注册表，区分只读工具和需要人工确认的写操作。"""

from app.schemas.contracts import ToolDefinition

TOOL_DEFINITIONS = [
    ToolDefinition(
        name="search_jobs",
        description="Search jobs by keyword",
        read_only=True,
        requires_confirmation=False,
        input_schema={"type": "object", "properties": {"keyword": {"type": "string"}}},
    ),
    ToolDefinition(
        name="get_job",
        description="Get a parsed job by ID",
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
        description="Get screening task status",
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
        description="Query ranked candidates",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {"task_id": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["task_id"],
        },
    ),
    ToolDefinition(
        name="get_candidate_detail",
        description="Get candidate-safe details",
        read_only=True,
        requires_confirmation=False,
        input_schema={
            "type": "object",
            "properties": {"task_id": {"type": "string"}, "candidate_code": {"type": "string"}},
            "required": ["task_id", "candidate_code"],
        },
    ),
    ToolDefinition(
        name="start_screening",
        description="Create a screening task",
        read_only=False,
        requires_confirmation=True,
        input_schema={"type": "object"},
    ),
    ToolDefinition(
        name="resolve_unknown",
        description="Resolve an unknown hard condition",
        read_only=False,
        requires_confirmation=True,
        input_schema={"type": "object"},
    ),
    ToolDefinition(
        name="manual_reorder",
        description="Manually reorder candidates",
        read_only=False,
        requires_confirmation=True,
        input_schema={"type": "object"},
    ),
    ToolDefinition(
        name="generate_interview_questions",
        description="Generate interview question drafts",
        read_only=False,
        requires_confirmation=True,
        input_schema={"type": "object"},
    ),
    ToolDefinition(
        name="generate_comment_draft",
        description="Generate a review comment draft",
        read_only=False,
        requires_confirmation=True,
        input_schema={"type": "object"},
    ),
    ToolDefinition(
        name="get_audit_log",
        description="Query audit records",
        read_only=True,
        requires_confirmation=False,
        input_schema={"type": "object", "properties": {"task_id": {"type": "string"}}},
    ),
]

TOOLS_BY_NAME = {tool.name: tool for tool in TOOL_DEFINITIONS}
