"""应用配置：集中读取环境变量，管理外部依赖和工程策略参数。

职责：
- 用 Pydantic Settings 从 .env 和环境变量加载数据库、Redis、MinIO、JWT、LLM 配置；
- 为任务重试、死信、Agent 路由、有限 ReAct 和 Prompt 版本提供可调策略；
- 通过 Field 约束数值上下界，避免错误配置进入运行时才暴露。

上游调用方：
- app.worker、app.services.*、app.agent.* 和数据库/存储客户端导入 settings；
- 单元测试通过 Settings 或 get_settings 注入测试配置。

下游依赖：
- pydantic-settings.BaseSettings：解析 .env 和环境变量；
- pydantic.Field：声明验证约束；functools.lru_cache：缓存单例配置。
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用运行时配置模型，集中承载所有可调参数。

    职责：给业务代码提供类型安全、带默认值和取值范围约束的配置对象；
    配置对象只负责“读值”，真正的重试、路由和队列行为由使用方实现。
    上游调用方：模块级 settings = get_settings()；测试可显式实例化 Settings。
    下游依赖：BaseSettings、SettingsConfigDict、Field。
    """

    # extra=ignore 允许 .env 中存在部署平台额外变量，不因无关字段阻塞启动；
    # env_file 读取本地 .env，生产环境仍可被真实环境变量覆盖。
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
    # 筛选任务自动重试与死信队列：只让任务级基础设施瞬态异常进入重试，
    # 参数错误、权限错误和未知程序缺陷直接进死信，避免无效重试消耗 Worker。
    task_retry_enabled: bool = True
    # 默认最多自动重试 3 次；上限限制为 10，防止配置失误造成长时间占用队列。
    task_max_retries: int = Field(default=3, ge=0, le=10)
    # 指数退避从 5 秒开始，单次等待最多 60 秒，20% 抖动用于错开同时失败的任务。
    task_retry_backoff_seconds: float = Field(default=5.0, ge=0.0, le=300.0)
    task_retry_backoff_max_seconds: float = Field(default=60.0, ge=0.0, le=3600.0)
    task_retry_jitter_ratio: float = Field(default=0.2, ge=0.0, le=0.5)
    # 死信通知使用独立队列，避免告警副本和正常筛选任务争夺同一批 Worker。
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
    """创建并缓存全局 Settings 实例，避免每次导入都重复解析环境变量。

    参数：无。
    返回：Settings：当前进程共享的配置单例。

    【被谁调用】：本模块创建 settings；测试和启动代码可显式调用以清理/刷新缓存。
    【调用了谁】：Settings 构造函数。
    """
    # lru_cache 让配置只解析一次；测试若修改环境变量，应先调用 get_settings.cache_clear()。
    return Settings()


settings = get_settings()
