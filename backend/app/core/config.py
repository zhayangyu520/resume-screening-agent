"""应用配置：读取环境变量，管理数据库、Redis、MinIO、JWT 和 DeepSeek 参数。"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "智能简历筛选与招聘助手"
    environment: Literal["development", "test", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"

    database_url: str = "mysql+pymysql://app:app_password@mysql:3306/resume_screening"
    redis_url: str = "redis://redis:6379/0"
    minio_endpoint: str = "minio:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "resume-files"
    minio_secure: bool = False

    jwt_secret: str = "dev-only-change-me-at-least-32-characters"
    jwt_access_ttl_minutes: int = 30
    jwt_refresh_ttl_days: int = 7

    task_dispatch_enabled: bool = True
    # 筛选任务自动重试与死信队列；仅任务级基础设施瞬态异常参与自动重试。
    task_retry_enabled: bool = True
    task_max_retries: int = Field(default=3, ge=0, le=10)
    task_retry_backoff_seconds: float = Field(default=5.0, ge=0.0, le=300.0)
    task_retry_backoff_max_seconds: float = Field(default=60.0, ge=0.0, le=3600.0)
    task_retry_jitter_ratio: float = Field(default=0.2, ge=0.0, le=0.5)
    task_dead_letter_queue: str = Field(
        default="screening.dead_letter", min_length=1, max_length=64
    )
    llm_mode: Literal["mock", "real"] = "mock"
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_request_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)
    llm_max_retries: int = Field(default=1, ge=0, le=3)
    llm_retry_backoff_seconds: float = Field(default=0.5, ge=0.0, le=10.0)
    llm_input_cost_per_million: float = Field(default=0.0, ge=0.0, le=10000.0)
    llm_output_cost_per_million: float = Field(default=0.0, ge=0.0, le=10000.0)

    # Agent 只读工具瞬态故障最多自动重试次数；写操作和权限错误永不自动重试。
    agent_read_tool_max_retries: int = Field(default=1, ge=0, le=2)
    agent_read_tool_retry_backoff_ms: int = Field(default=50, ge=0, le=1000)

    # V5 三层意图路由：规则 -> 轻量语义 -> LLM 兜底。
    agent_semantic_routing_enabled: bool = True
    agent_semantic_threshold: float = Field(default=0.45, ge=0, le=1)
    agent_semantic_margin: float = Field(default=0.08, ge=0, le=1)
    agent_semantic_unknown_threshold: float = Field(default=0.35, ge=0, le=1)
    agent_llm_routing_enabled: bool = True
    agent_llm_confidence_threshold: float = Field(default=0.60, ge=0, le=1)
    agent_llm_circuit_failure_threshold: int = Field(default=3, ge=1, le=20)
    agent_llm_circuit_recovery_seconds: float = Field(default=60.0, ge=1.0, le=3600.0)

    # 路由专用预算：避免复用抽取任务的 15s 长超时导致在线等待过久。
    agent_llm_router_timeout_seconds: float = Field(default=5.0, ge=1.0, le=60.0)
    agent_llm_router_max_retries: int = Field(default=1, ge=0, le=2)
    agent_llm_router_retry_backoff_seconds: float = Field(default=0.3, ge=0.0, le=5.0)
    agent_llm_router_max_concurrency: int = Field(default=4, ge=1, le=32)
    agent_llm_router_queue_timeout_seconds: float = Field(default=1.0, ge=0.0, le=30.0)

    # 多意图只读计划开关与最大步骤数；默认关闭，避免改动既有单意图行为。
    agent_multi_intent_plan_enabled: bool = False
    agent_plan_max_steps: int = Field(default=3, ge=2, le=6)
    agent_plan_writes_enabled: bool = False

    # Prompt 运行时版本选择；切换版本即可回滚，无需改业务代码。
    resume_prompt_version: str = "resume-extract-v1"
    jd_prompt_version: str = "jd-parse-v1"
    agent_router_prompt_version: str = "agent-router-v1"
    agent_planner_prompt_version: str = "agent-planner-v1"
    agent_react_prompt_version: str = "agent-react-v1"
    agent_answer_prompt_version: str = "agent-answer-v1"

    # 有限 ReAct 只读开放式分析：默认关闭，限制步数和工具调用次数。
    agent_react_enabled: bool = False
    agent_react_max_steps: int = Field(default=4, ge=1, le=8)
    agent_react_max_tool_calls: int = Field(default=6, ge=1, le=12)

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )
    max_upload_size_bytes: int = 20 * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
