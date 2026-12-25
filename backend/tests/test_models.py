"""ORM 模型元数据测试：验证核心表、唯一约束和安全表均已注册。"""

from app.models import Base


def test_core_tables_are_registered() -> None:
    expected = {
        "users",
        "jobs",
        "job_versions",
        "files",
        "resume_batches",
        "resumes",
        "resume_versions",
        "resume_sensitive",
        "resume_corrections",
        "screening_tasks",
        "screening_results",
        "evidence",
        "review_actions",
        "interview_questions",
        "review_comments",
        "agent_threads",
        "agent_messages",
        "tool_invocations",
        "confirmation_tokens",
        "dead_letter_tasks",
        "agent_events",
        "audit_events",
    }
    assert expected.issubset(set(Base.metadata.tables))


def test_sensitive_fields_are_separate_from_resume_versions() -> None:
    resume_version_columns = set(Base.metadata.tables["resume_versions"].columns.keys())
    sensitive_columns = set(Base.metadata.tables["resume_sensitive"].columns.keys())
    assert {"phone_encrypted", "email_encrypted", "gender_encrypted"}.issubset(sensitive_columns)
    assert {"phone_encrypted", "email_encrypted", "gender_encrypted"}.isdisjoint(
        resume_version_columns
    )


def test_task_and_result_uniqueness_constraints_exist() -> None:
    task_constraints = {c.name for c in Base.metadata.tables["screening_tasks"].constraints}
    result_constraints = {c.name for c in Base.metadata.tables["screening_results"].constraints}
    assert "uq_screening_tasks_idempotency_key" in task_constraints
    assert "uq_results_task_resume_version" in result_constraints
