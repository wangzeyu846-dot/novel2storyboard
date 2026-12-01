"""桌面线程内的观察会话；没有显式注入时，所有钩子均为空操作。"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from .writer import DEFAULT_RECORDER, ObservationWriter

if TYPE_CHECKING:
    from novel2storyboard.pipeline.llm import LLMClient
    from novel2storyboard.server.models import JobSnapshot

    from .generation import Generation


def isolated[**P, R](function: Callable[P, R]) -> Callable[P, R | None]:
    """只包观察代码，绝不包业务；记录器自身故障不能触发业务重试。"""

    @wraps(function)
    def call(*args: P.args, **kwargs: P.kwargs) -> R | None:
        try:
            return function(*args, **kwargs)
        except Exception:  # noqa: BLE001 — 附加观察的异常在此有界放弃，不含业务调用。
            batch = current.get()
            if batch is not None:
                batch.incomplete = True
            return None

    return call


def uid() -> str:
    return str(uuid4())


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def model_name(value: str) -> str:
    return value if re.fullmatch(r"[a-z0-9.-]{1,64}", value) else "unknown"


def failure_reason(error: Exception) -> str:
    # 延迟导入避免观察基础反向初始化业务模块；仅看类型，不读异常正文。
    from novel2storyboard.pipeline.cost import BudgetExceeded
    from novel2storyboard.pipeline.llm import LLMError
    from novel2storyboard.pipeline.units import UnitError

    if isinstance(error, BudgetExceeded):
        return "budget_limit"
    if isinstance(error, LLMError):
        return "model_failure"
    if isinstance(error, UnitError):
        return "invalid_content"
    return "save_failure" if isinstance(error, OSError) else "unknown"


class Batch:
    def __init__(self, root: Path, project_id: str, job_id: str, trigger: str, source: str):
        # 每个任务独立持有写入器，不把多线程来源塞进同一个非阻塞锁和缺口会话。
        self.writer = ObservationWriter(root, project_id)
        self.project_id, self.job_id, self.trigger, self.source = (
            project_id,
            job_id,
            trigger,
            source,
        )
        self.session_id, self.batch_id = uid(), uid()
        self.generation: Generation | None = None
        self.failure = "unknown"
        self.finished = False
        self.incomplete = False
        self.started = False
        self.started_at = utc_now()

    @isolated
    def start(self) -> None:
        if not self.started:
            self.started = True
            self.emit(
                "batch_started",
                batchId=self.batch_id,
                jobId=self.job_id,
                trigger=self.trigger,
                occurredAt=self.started_at,
            )

    @isolated
    def start_for_client(self, client: LLMClient) -> None:
        self.source = _source(client) or "desktop"
        self.start()

    def emit(self, kind: str, **fields: object) -> None:
        try:
            result = self.writer.record(
                {
                    "schemaVersion": 1,
                    "eventId": uid(),
                    "eventType": kind,
                    "projectId": self.project_id,
                    "occurredAt": utc_now(),
                    "producerVersion": "0.1.0",
                    "source": self.source,
                    "recordingSessionId": self.session_id,
                    **fields,
                }
            )
            if result.status not in {"stored", "duplicate", "disabled"}:
                self.incomplete = True
        except Exception:  # noqa: BLE001 — 末事件可能已脱离上下文，仍标记本实例。
            self.incomplete = True

    @isolated
    def finish(self, outcome: str) -> None:
        if not self.finished:
            self.finished = True
            self.emit(
                "batch_finished",
                batchId=self.batch_id,
                outcome=outcome,
                failureReason=self.failure if outcome == "failed" else None,
            )

    @isolated
    def finish_job(self, snapshot: Callable[[], JobSnapshot]) -> None:
        state = snapshot().state
        if state in {"finished", "failed", "cancelled"}:
            self.finish("completed" if state == "finished" else state)
        else:
            self.incomplete = True  # interrupted 没有可靠终态，不补成功或失败。


class EmptyBatch:
    writer = DEFAULT_RECORDER
    incomplete = True

    def finish(self, outcome: str) -> None:
        pass

    def start_for_client(self, client: LLMClient) -> None:
        pass

    def finish_job(self, snapshot: Callable[[], JobSnapshot]) -> None:
        pass


current: ContextVar[Batch | None] = ContextVar("observation_batch", default=None)


@isolated
def _start(root: Path, project_id: str, job_id: str, trigger: str, source: str) -> Batch:
    return Batch(root, project_id, job_id, trigger, source)


@contextmanager
def record_batch(
    root: Path,
    project_id: str,
    job_id: str,
    trigger: str,
    *,
    source: Literal["desktop", "fixture"] = "desktop",
) -> Iterator[Batch | EmptyBatch]:
    batch = _start(root, project_id, job_id, trigger, source)
    token = current.set(batch)
    try:
        if batch is not None:
            batch.start()
        yield batch or EmptyBatch()
    except Exception as error:
        if batch is not None:
            _fail(batch, error)
        raise
    finally:
        # 进程中断类 BaseException 不补终态；下个任务不会继承旧 ID。
        current.reset(token)


@isolated
def _fail(batch: Batch, error: Exception, *, finish: bool = True) -> None:
    batch.failure = failure_reason(error)
    if finish:
        batch.finish("failed")


@isolated
def _source(client: LLMClient) -> Literal["desktop", "fixture"]:
    return "fixture" if getattr(client, "execution_mode", None) == "simulated" else "desktop"


@contextmanager
def record_job(root: Path, job: JobSnapshot) -> Iterator[Batch | EmptyBatch]:
    """创建客户端前分配批次；来源确定后发布起点，终态等旧任务存储确定。"""
    batch = _start(root, job.project_id, job.job_id, job.action, "desktop")
    token = current.set(batch)
    try:
        yield batch or EmptyBatch()
    except BaseException as error:
        if batch is not None:
            batch.start()
            if isinstance(error, Exception):
                _fail(batch, error, finish=False)
        raise
    finally:
        current.reset(token)
