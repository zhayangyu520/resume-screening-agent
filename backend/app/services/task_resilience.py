"""筛选任务级重试分类：判断异常能否安全重试，并计算退避和状态流转。

职责：
- 把底层基础设施异常翻译成稳定的 TaskFailure，避免原始异常泄漏到接口；
- 根据重试开关、异常类型和次数上限决定是否自动重试；
- 用指数退避与随机抖动降低故障恢复瞬间的重试风暴；
- 将等待重试的任务写回 queued，并与审计事件保持同一事务。

上游调用方：
- app.worker.handle_task_failure：Worker 捕获任务异常后调用本模块；
- tests/test_task_resilience.py：单元测试直接验证分类、退避和状态写入。

下游依赖：
- app.core.config.settings：读取任务重试次数、退避上限和抖动比例；
- app.models.screening.ScreeningTask：持久化 retry_count、next_retry_at 等字段；
- app.services.audit.record_audit_event：记录 retry_scheduled 审计事件；
- SQLAlchemy、Redis、Kombu 异常类型：识别可恢复的瞬态基础设施故障。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import RedisError
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.screening import ScreeningTask
from app.schemas.contracts import TaskStatus
from app.services.audit import record_audit_event


@dataclass(frozen=True)
class TaskFailure:
    """描述一次筛选任务故障的安全分类结果。

    职责：把原始异常压缩为“错误码 + 安全提示 + 是否可重试”，
    防止 SQL、文件路径、密钥或堆栈直接进入业务响应。
    上游调用方：task_resilience.decide_task_retry、worker.handle_task_failure、
    dead_letters.record_dead_letter。
    下游依赖：无，本类只保存值，不触发数据库或网络操作。
    """

    error_code: str
    message: str
    retryable: bool


@dataclass(frozen=True)
class RetryDecision:
    """描述本轮是否重试、安全分类和下一次等待秒数。

    职责：把“异常分类 + 当前次数 + 策略配置”收敛为一个不可变结果，
    让 Worker 不散落判断条件，也让测试可以直接断言决策结果。
    上游调用方：task_resilience.decide_task_retry。
    下游依赖：TaskFailure（保存本次故障的安全分类）。
    """

    should_retry: bool
    retryable: bool
    failure: TaskFailure
    current_retries: int
    max_retries: int
    countdown_seconds: float


def classify_task_exception(exc: Exception) -> TaskFailure:
    """把原始异常转换成可安全展示、可判断的 TaskFailure。

    参数：
    - exc：Worker 捕获到的异常对象，类型为 Exception。

    返回：
    - TaskFailure：包含稳定 error_code、安全 message 和 retryable 标记。

    【被谁调用】：task_resilience.decide_task_retry；重试分类相关单元测试。
    【调用了谁】：isinstance 类型判断；getattr 读取 DBAPIError.connection_invalidated。
    """

    # 第一步：只把网络、数据库连接、Redis/Kombu 等明确瞬态异常标为可重试；
    # 这些故障通常是基础设施短暂不可用，恢复后同一任务有机会直接执行成功。
    if isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
            OperationalError,
            SQLAlchemyTimeoutError,
            RedisError,
            KombuOperationalError,
        ),
    ):
        return TaskFailure(
            error_code="transient_error",
            message="筛选任务遇到临时基础设施故障，已进入安全重试流程。",
            retryable=True,
        )
    # SQLAlchemy 的 DBAPIError 范围很宽，只有连接已失效才适合重试；
    # SQL 语法错误或约束冲突属于确定性失败，重试只会重复消耗 Worker。
    if isinstance(exc, DBAPIError) and bool(getattr(exc, "connection_invalidated", False)):
        return TaskFailure(
            error_code="transient_error",
            message="数据库连接临时失效，任务已进入安全重试流程。",
            retryable=True,
        )
    # 参数或关联数据无效时，输入不会因重试自动变正确，因此必须交给人工核对。
    if isinstance(exc, ValueError):
        return TaskFailure(
            error_code="invalid_arguments",
            message="筛选任务参数或关联数据无效，不自动重试，需人工核对。",
            retryable=False,
        )
    # 无法确认属于瞬态故障的异常一律保守处理，避免隐藏的程序缺陷无限重试。
    return TaskFailure(
        error_code="internal_error",
        message="筛选任务执行遇到内部错误，已安全停止并进入死信处理。",
        retryable=False,
    )


def compute_retry_countdown(
    retry_number: int,
    *,
    base_seconds: float | None = None,
    max_seconds: float | None = None,
    jitter_ratio: float | None = None,
    random_value: float | None = None,
) -> float:
    """按指数退避计算下一次重试的等待秒数。

    参数：
    - retry_number：准备安排第几次重试，0 表示第一次重试；
    - base_seconds：可选基础等待秒数，None 时读取 settings.task_retry_backoff_seconds；
    - max_seconds：可选指数退避上限，None 时读取 settings.task_retry_backoff_max_seconds；
    - jitter_ratio：可选 ± 抖动比例，None 时读取 settings.task_retry_jitter_ratio；
    - random_value：可选 [0, 1] 随机样本，仅用于测试中构造确定性结果。

    返回：
    - float：四舍五入到 3 位小数、且不小于 0 的等待秒数。

    【被谁调用】：task_resilience.decide_task_retry；退避计算单元测试。
    【调用了谁】：settings 配置；random.random；min/max/round 数学运算。
    """

    # 显式参数优先于全局配置，便于测试注入固定值；生产路径默认使用 settings。
    base = settings.task_retry_backoff_seconds if base_seconds is None else base_seconds
    maximum = settings.task_retry_backoff_max_seconds if max_seconds is None else max_seconds
    ratio = settings.task_retry_jitter_ratio if jitter_ratio is None else jitter_ratio
    # 第二步：按 2 的幂做指数增长，再截断到最大阈值；
    # 防负值或负次数造成意外缩短等待时间，也防止长时间指数膨胀。
    raw = max(0.0, float(base)) * (2 ** max(0, int(retry_number)))
    capped = min(max(0.0, float(maximum)), raw)
    # 没有等待时间或关闭抖动时直接返回，避免随机数影响确定性测试。
    if capped <= 0 or ratio <= 0:
        return round(capped, 3)
    # 第三步：将随机样本映射到 [-ratio, +ratio]，并将最大抖动限制在 50%；
    # 随机错峰可避免多个任务在同一秒同时重试，冲垮刚恢复的数据库或 Redis。
    sample = random.random() if random_value is None else min(1.0, max(0.0, random_value))
    factor = 1.0 + (sample * 2.0 - 1.0) * min(0.5, max(0.0, ratio))
    return round(max(0.0, capped * factor), 3)


def decide_task_retry(
    exc: Exception,
    *,
    current_retries: int,
    max_retries: int | None = None,
    enabled: bool | None = None,
) -> RetryDecision:
    """综合异常分类、重试开关和次数上限，决定本轮是否自动重试。

    参数：
    - exc：本次捕获到的异常对象；
    - current_retries：已经安排过的自动重试次数，不包含首次执行；
    - max_retries：可选最大重试次数，None 时使用全局配置；
    - enabled：可选重试开关，便于测试或单任务策略覆盖。

    返回：
    - RetryDecision：包含 should_retry、安全分类、次数快照和退避秒数。

    【被谁调用】：worker.handle_task_failure；重试决策单元测试。
    【调用了谁】：classify_task_exception、compute_retry_countdown、settings。
    """

    # 先判定异常性质，再计算次数预算；不可重试异常不能因为启用重试就进入队列。
    failure = classify_task_exception(exc)
    limit = settings.task_max_retries if max_retries is None else max(0, int(max_retries))
    retry_enabled = settings.task_retry_enabled if enabled is None else bool(enabled)
    retries = max(0, int(current_retries))
    # 三个条件必须同时成立：全局开关开启、异常可重试、尚未达到上限。
    # current_retries 表示已经“安排过”的重试，首次执行本身不占重试次数。
    should_retry = retry_enabled and failure.retryable and retries < limit
    countdown = compute_retry_countdown(retries) if should_retry else 0.0
    return RetryDecision(
        should_retry=should_retry,
        retryable=failure.retryable,
        failure=failure,
        current_retries=retries,
        max_retries=limit,
        countdown_seconds=countdown,
    )


def mark_task_retry_scheduled(
    db: Session,
    *,
    task_id: int,
    failure: TaskFailure,
    retry_count: int,
    max_retries: int,
    countdown_seconds: float,
    celery_task_id: str | None,
    trace_id: str | None,
) -> ScreeningTask | None:
    """在真正重新投递前，把任务写回 queued 并记录重试审计快照。

    参数：
    - db：调用方持有的 SQLAlchemy Session；
    - task_id：screening_tasks 主键；
    - failure：本次失败的安全分类；
    - retry_count：累计已安排的重试次数；
    - max_retries：当前任务允许的最大重试次数；
    - countdown_seconds：本次等待重投的秒数；
    - celery_task_id：Celery 任务 ID，用于关联日志和审计；
    - trace_id：请求链路追踪编号。

    返回：
    - ScreeningTask | None：更新后的任务；任务不存在时返回 None，
      已取消时返回原任务供调用方识别状态。

    【被谁调用】：worker.handle_task_failure。
    【调用了谁】：Session.get、record_audit_event、Session.commit、Session.refresh。
    """

    # 重新读取任务状态，因为用户在失败后、重试消息投递前可能已经取消任务；
    # 取消优先级高于自动重试，不能把已取消任务覆盖回 queued。
    task = db.get(ScreeningTask, task_id)
    if task is None or task.status == TaskStatus.CANCELLED.value:
        return task
    # 等待期间保持 queued，让前端显示“等待重试”，并允许用户继续取消。
    next_retry_at = datetime.now(UTC) + timedelta(seconds=max(0.0, countdown_seconds))
    task.status = TaskStatus.QUEUED.value
    task.progress = 0.0
    task.retry_count = retry_count
    task.max_retries = max_retries
    task.last_error_code = failure.error_code
    task.next_retry_at = next_retry_at
    task.dead_lettered_at = None
    task.error_message = (
        f"任务执行临时失败，将在约 {countdown_seconds:g} 秒后进行"
        f"第 {retry_count}/{max_retries} 次自动重试。"
    )
    # 业务状态和 retry_scheduled 审计必须在同一事务提交；
    # commit=False 让审计只 flush，最后统一 commit，避免出现状态已变但审计缺失。
    record_audit_event(
        db,
        actor_id=task.created_by,
        action="screening_task.retry_scheduled",
        entity_type="screening_task",
        entity_id=task.task_code,
        task_id=task.id,
        input_hash=task.input_hash,
        detail_json={
            "retry_count": retry_count,
            "max_retries": max_retries,
            "error_code": failure.error_code,
            "countdown_seconds": countdown_seconds,
            "celery_task_id": celery_task_id,
            "trace_id": trace_id,
        },
        model_version=task.model_version,
        prompt_version=task.prompt_version,
        rule_version=task.rule_version,
        commit=False,
    )
    db.commit()
    db.refresh(task)
    return task