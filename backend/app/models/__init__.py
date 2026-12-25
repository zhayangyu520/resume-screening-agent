"""ORM 模型统一导出，导入本模块即可注册所有表到 Base.metadata。"""

from app.models.agent import (
    AgentEvent,
    AgentMessage,
    AgentThread,
    ConfirmationToken,
    ToolInvocation,
)
from app.models.audit import AuditEvent
from app.models.base import Base
from app.models.job import Job, JobVersion
from app.models.resume import (
    Resume,
    ResumeBatch,
    ResumeCorrection,
    ResumeSensitive,
    ResumeVersion,
    StoredFile,
)
from app.models.review import InterviewQuestion, ReviewAction, ReviewComment
from app.models.screening import DeadLetterTask, Evidence, ScreeningResult, ScreeningTask
from app.models.user import User

__all__ = [
    "AgentEvent",
    "AgentMessage",
    "AgentThread",
    "AuditEvent",
    "Base",
    "ConfirmationToken",
    "DeadLetterTask",
    "Evidence",
    "InterviewQuestion",
    "Job",
    "JobVersion",
    "Resume",
    "ResumeBatch",
    "ResumeCorrection",
    "ResumeSensitive",
    "ResumeVersion",
    "ReviewAction",
    "ReviewComment",
    "ScreeningResult",
    "ScreeningTask",
    "StoredFile",
    "ToolInvocation",
    "User",
]
