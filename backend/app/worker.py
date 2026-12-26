"""Celery Worker 入口：执行筛选任务，并在失败时自动重试或持久化死信。

职责：
- 配置筛选任务的 Redis broker、队列、延迟确认和 Worker 丢失后的重投；
- 消费 screening.run_task，调用筛选执行器；
- 捕获任务级异常后，委托 task_resilience 判断自动重试或进入死信；
- 终态失败时把安全摘要写入 dead_letter_tasks，并发送独立通知副本；
- 把 trace_id 和 Celery 任务 ID 贯穿执行、重试、死信和日志。

上游调用方：
- app.services.screening_tasks._dispatch_screening_task：创建任务后派发；
- app.services.dead_letters.requeue_dead_letter：管理员人工重投时再次派发；
- Celery Worker 进程：启动后从队列消费并调用本模块任务函数。

下游依赖：
- app.services.screening_runner.execute_screening_task：实际执行解析、评分和落库；
- app.services.task_resilience：异常分类、退避计算和 queued 状态写入；
- app.services.dead_letters.record_dead_letter：持久化终态死信；
- app.db.session.SessionLocal：每次 Celery 尝试使用独立数据库会话；
- app.core.request_context：传播并清理 trace_id/request_id。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from celery import Celery
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.request_context import (
    get_trace_id,
    new_trace_id,
    reset_request_id,
    reset_trace_id,
    set_request_id,
    set_trace_id,
)
from app.models.screening import ScreeningTask
from app.schemas.contracts import TaskStatus
from app.services.dead_letters import record_dead_letter
from app.services.task_resilience import (
    decide_task_retry,
    mark_task_retry_scheduled,
)

logger = logging.getLogger(__name__)

SCREENING_TASK_QUEUE = "screening"
SCREENING_TASK_NAME = "screening.run_task"

celery_app = Celery("resume_screening", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    task_default_queue=SCREENING_TASK_QUEUE,
    # 延迟确认：Worker 完成执行后才 ack；进程中途退出时消息不会被视为已成功消费。
    task_acks_late=True,
    # Worker 异常丢失时拒绝并重投消息；业务层依靠幂等约束吸收“至少一次”投递。
    task_reject_on_worker_lost=True,
    # 长任务一次只预取一条，避免单个 Worker 囤积消息、故障时拖慢其他用户的任务。
    worker_prefetch_multiplier=1,
)


@dataclass(frozen=True)
class FailureOutcome:
    """描述一次任务失败后要执行的动作。

    职责：把“继续重试、进入死信、任务已取消”三种分支封装成一个不可变结果，
    让 run_screening_task 不直接散落条件判断，测试也无需真实 Redis。

    上游调用方：worker.handle_task_failure 构造并返回。
    下游依赖：worker.run_screening_task 根据 action 决定 retry、通知或抛错。
    """

    action: Literal["retry", "dead_letter", "cancelled"]
    countdown_seconds: float = 0.0
    retry_count: int = 0
    max_retries: int = 0
    dead_letter_id: int | None = None
    dead_letter_created: bool = False
    task_code: str | None = None


def _task_args(task_id: int, retry_failed_only: bool) -> list[object]:
    """还原死信记录中用于人工重投的原始 Celery 位置参数。

    参数：
    - task_id：screening_tasks 主键；
    - retry_failed_only：是否只重试上次解析失败的简历文件。

    返回：
    - list[object]：普通任务为 [task_id]，失败文件重试为 [task_id, True]。

    【被谁调用】：worker.handle_task_failure 在写入死信记录时调用。
    【调用了谁】：无外部依赖，仅根据布尔值构造参数列表。
    """
    # 仅当调用方明确要求重试失败文件时才附带第二个参数，保持普通任务参数兼容。
    return [task_id, True] if retry_failed_only else [task_id]


def handle_task_failure(
    db: Session,
    *,
    task_id: int,
    exc: Exception,
    current_retries: int,
    celery_task_id: str | None,
    trace_id: str | None,
    retry_failed_only: bool = False,
) -> FailureOutcome:
    """根据异常和任务状态决定重试、死信或取消，并完成状态持久化。

    参数：
    - db：当前 Worker 尝试使用的 SQLAlchemy Session；
    - task_id：screening_tasks 主键；
    - exc：本次捕获到的原始异常；
    - current_retries：Celery 请求携带的已重试次数；
    - celery_task_id：Celery 任务 ID，用于死信幂等和日志追踪；
    - trace_id：整条执行链路的追踪编号；
    - retry_failed_only：本次是否只重试失败文件的标记。

    返回：
    - FailureOutcome：告诉主流程继续 retry、进入 dead_letter 或直接按 cancelled 结束。

    【被谁调用】：worker.run_screening_task 的异常处理分支。
    【调用了谁】：Session.get、decide_task_retry、mark_task_retry_scheduled、
    record_dead_letter、_task_args。
    """

    # 取消是用户的明确意图，优先级高于自动重试；已取消任务不能再次执行。
    task = db.get(ScreeningTask, task_id)
    if task is not None and task.status == TaskStatus.CANCELLED.value:
        return FailureOutcome(action="cancelled", task_code=task.task_code)

    # Celery 请求重试次数和业务表重试次数可能因重投递短暂不一致，
    # 取较大值可避免降级计数导致无限重试。
    effective_retries = max(
        max(0, int(current_retries)),
        int(task.retry_count or 0) if task is not None else 0,
    )
    max_retries = int(task.max_retries) if task is not None else settings.task_max_retries
    # 由独立策略模块统一判断，避免 Worker 自己硬编码“哪些错误该重试”。
    decision = decide_task_retry(
        exc,
        current_retries=effective_retries,
        max_retries=max_retries,
    )

    # 只有任务记录仍存在且策略允许时才安排自动重试；
    # 写入 queued 后再抛 Celery Retry，保证前端能看到等待重试状态。
    if decision.should_retry and task is not None:
        next_retry_count = effective_retries + 1
        scheduled = mark_task_retry_scheduled(
            db,
            task_id=task_id,
            failure=decision.failure,
            retry_count=next_retry_count,
            max_retries=decision.max_retries,
            countdown_seconds=decision.countdown_seconds,
            celery_task_id=celery_task_id,
            trace_id=trace_id,
        )
        # 标记重试期间用户仍可能取消任务，因此更新后再检查一次最终状态。
        if scheduled is not None and scheduled.status == TaskStatus.CANCELLED.value:
            return FailureOutcome(action="cancelled", task_code=scheduled.task_code)
        if scheduled is not None:
            return FailureOutcome(
                action="retry",
                countdown_seconds=decision.countdown_seconds,
                retry_count=next_retry_count,
                max_retries=decision.max_retries,
                task_code=scheduled.task_code,
            )

    # 走到这里说明异常不可重试、重试次数耗尽或任务记录缺失；
    # 统一落死信，保留安全摘要和人工处理所需的最小上下文。
    dead_letter, created = record_dead_letter(
        db,
        task_id=task_id,
        task_name=SCREENING_TASK_NAME,
        queue_name=SCREENING_TASK_QUEUE,
        args=_task_args(task_id, retry_failed_only),
        kwargs={},
        exc=exc,
        failure=decision.failure,
        retry_count=effective_retries,
        max_retries=decision.max_retries,
        celery_task_id=celery_task_id,
        trace_id=trace_id,
    )
    return FailureOutcome(
        action="dead_letter",
        retry_count=effective_retries,
        max_retries=decision.max_retries,
        dead_letter_id=dead_letter.id,
        dead_letter_created=created,
        task_code=task.task_code if task is not None else dead_letter.task_code,
    )


def enqueue_dead_letter_notification(dead_letter_id: int, trace_id: str | None) -> bool:
    """向独立死信队列投递一条通知副本，供告警或运营消费者观察。

    参数：
    - dead_letter_id：dead_letter_tasks 主键；
    - trace_id：需要透传到通知消费侧的链路追踪编号。

    返回：
    - bool：True 表示消息已提交到 broker；False 表示通知失败但数据库死信仍在。

    【被谁调用】：worker.run_screening_task 在首次创建死信后调用。
    【调用了谁】：dead_letter_notification.apply_async、logger.exception。
    """

    # 数据库死信表是事实源，broker 通知只是旁路能力；
    # 因此发送失败必须记录日志，但不能覆盖已成功持久化的死信状态。
    try:
        dead_letter_notification.apply_async(
            args=[dead_letter_id],
            queue=settings.task_dead_letter_queue,
            headers={"trace_id": trace_id} if trace_id else {},
        )
        return True
    except Exception:
        logger.exception(
            "dead letter notification dispatch failed dead_letter_id=%s trace_id=%s",
            dead_letter_id,
            trace_id,
        )
        return False


@celery_app.task(name="health.ping")
def ping() -> str:
    """执行最小健康检查，验证 Worker 能连接 Redis 并读取任务。

    参数：无。
    返回：字符串 `pong`。

    【被谁调用】：手工健康检查或 Celery Worker 连通性测试。
    【调用了谁】：无外部依赖。
    """

    return "pong"


@celery_app.task(name="screening.dead_letter")
def dead_letter_notification(dead_letter_id: int) -> dict:
    """记录死信通知消息，不修改业务状态。

    功能：当独立消费者监听 screening.dead_letter 队列时，记录死信 ID 和 trace_id；
    真正的重投/丢弃状态仍由 dead_letter_tasks 表决定。

    参数：
    - dead_letter_id：死信表主键，由 enqueue_dead_letter_notification 传入。

    返回：
    - dict：包含 dead_letter_id、queue 和 trace_id 的轻量确认信息。

    【被谁调用】：Celery 消费 screening.dead_letter 队列时回调。
    【调用了谁】：get_trace_id、new_trace_id、logger.warning、settings。
    """

    # 优先沿用派发方透传的 trace_id；缺失时补一个新编号，避免通知日志断链。
    trace_id = get_trace_id() or new_trace_id()
    logger.warning(
        "dead letter message observed dead_letter_id=%s trace_id=%s",
        dead_letter_id,
        trace_id,
    )
    return {
        "dead_letter_id": dead_letter_id,
        "queue": settings.task_dead_letter_queue,
        "trace_id": trace_id,
    }


@celery_app.task(
    bind=True,
    name=SCREENING_TASK_NAME,
    acks_late=True,
    reject_on_worker_lost=True,
)
def run_screening_task(self, task_id: int, retry_failed_only: bool = False) -> dict:
    """Celery 筛选任务主入口，执行任务并在异常时调度重试或死信。

    参数：
    - self：Celery bind=True 任务实例，提供 request、retries 和 retry()；
    - task_id：screening_tasks 数据库主键；
    - retry_failed_only：是否只处理人工重试的失败文件。

    返回：
    - dict：任务编号、状态、处理数量、耗时和 trace_id；
      若安排自动重试或终态失败，则分别抛出 Celery Retry 或原始异常。

    【被谁调用】：Celery Worker 消费 screening 队列；screening_tasks 和
    dead_letters 通过 apply_async 派发。
    【调用了谁】：SessionLocal、execute_screening_task、handle_task_failure、
    self.retry、enqueue_dead_letter_notification、request_context 相关函数。
    """

    from app.db.session import SessionLocal
    from app.services.screening_runner import execute_screening_task

    # 第一步：从消息 headers 恢复 trace_id；重试和人工重投时沿用原编号，
    # 缺失才生成新编号，保证跨 API、Celery 与死信的日志可以串成一条链路。
    headers = getattr(self.request, "headers", None) or {}
    raw_trace_id = headers.get("trace_id") or get_trace_id() or new_trace_id()
    trace_id = str(raw_trace_id).strip() or new_trace_id()
    # set_* 返回重置令牌，finally 中按原值恢复，避免 Worker 线程复用时污染下一个任务。
    trace_token = set_trace_id(trace_id)
    request_token = set_request_id(trace_id)
    celery_task_id = getattr(self.request, "id", None)
    current_retries = int(getattr(self.request, "retries", 0) or 0)

    # 每次 Celery 尝试创建独立 Session：失败后重新投递时不会继承旧事务的异常状态。
    db = SessionLocal()
    try:
        logger.info("screening.run_task started task_id=%s trace_id=%s", task_id, trace_id)
        # 仅为失败文件重试时显式传参；保持默认调用签名兼容已有测试替身和外部 monkeypatch。
        if retry_failed_only:
            summary = execute_screening_task(db, task_id, retry_failed_only=True)
        else:
            summary = execute_screening_task(db, task_id)
        logger.info(
            "screening.run_task finished task_id=%s status=%s trace_id=%s",
            task_id,
            summary.status,
            trace_id,
        )
        return {
            "task_code": summary.task_code,
            "status": summary.status,
            "total": summary.total,
            "completed": summary.completed,
            "failed": summary.failed,
            "result_count": summary.result_count,
            "duration_ms": summary.duration_ms,
            "resume_pipeline_ms": summary.resume_pipeline_ms,
            "rank_persist_ms": summary.rank_persist_ms,
            "trace_id": trace_id,
        }
    # 第二步：筛选执行器已负责回滚业务事务并标记 failed，这里根据原始异常
    # 统一决定自动重试、人工死信或忽略用户已取消的任务。
    except Exception as exc:
        logger.exception("screening.run_task failed task_id=%s trace_id=%s", task_id, trace_id)
        try:
            outcome = handle_task_failure(
                db,
                task_id=task_id,
                exc=exc,
                current_retries=current_retries,
                celery_task_id=str(celery_task_id) if celery_task_id else None,
                trace_id=trace_id,
                retry_failed_only=retry_failed_only,
            )
        except Exception:
            logger.exception(
                "screening.run_task failed to persist failure state task_id=%s trace_id=%s",
                task_id,
                trace_id,
            )
            raise

        # 用户取消属于正常终态，不抛异常，防止 Celery 把取消动作误判为失败并重试。
        if outcome.action == "cancelled":
            return {
                "task_code": outcome.task_code,
                "status": TaskStatus.CANCELLED.value,
                "total": 0,
                "completed": 0,
                "failed": 0,
                "result_count": 0,
                "duration_ms": 0,
                "resume_pipeline_ms": 0,
                "rank_persist_ms": 0,
                "trace_id": trace_id,
            }
        # 业务表已先写为 queued；self.retry 只负责把同一任务延迟放回筛选队列。
        if outcome.action == "retry":
            logger.warning(
                "screening.run_task retry scheduled task_id=%s retry=%s/%s "
                "countdown=%ss trace_id=%s",
                task_id,
                outcome.retry_count,
                outcome.max_retries,
                outcome.countdown_seconds,
                trace_id,
            )
            raise self.retry(
                exc=exc,
                countdown=outcome.countdown_seconds,
                max_retries=outcome.max_retries,
            ) from exc

        # 只有本次首次创建死信才发通知，幂等命中旧记录时不重复制造消息。
        if outcome.dead_letter_created and outcome.dead_letter_id is not None:
            enqueue_dead_letter_notification(outcome.dead_letter_id, trace_id)
        logger.error(
            "screening.run_task dead-lettered task_id=%s dead_letter_id=%s trace_id=%s",
            task_id,
            outcome.dead_letter_id,
            trace_id,
        )
        raise
    # 无论成功、重试还是失败都释放数据库连接并恢复线程上下文，防止连接和 trace_id 泄漏。
    finally:
        db.close()
        reset_request_id(request_token)
        reset_trace_id(trace_token)