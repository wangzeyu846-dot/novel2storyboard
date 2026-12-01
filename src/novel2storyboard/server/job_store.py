"""有限任务历史和事件快照；不保存原文、模型内容或凭据。"""

import asyncio
import math
from collections.abc import Callable
from pathlib import Path
from stat import S_ISREG
from threading import RLock
from uuid import UUID

from pydantic import BaseModel, Field

from novel2storyboard.pipeline.config_io import atomic_write
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.job_confirmation import check_binding
from novel2storyboard.server.models import (
    JobEvent,
    JobEventMessage,
    JobSnapshot,
    JobSnapshotMessage,
)
from novel2storyboard.server.storage import checked_path

TERMINAL = frozenset({"cancelled", "finished", "failed", "interrupted"})
_HISTORY_LIMIT = 20


class JobRecord(BaseModel):
    request_id: str
    quote_id: str
    force: bool
    snapshot: JobSnapshot
    events: list[JobEvent] = Field(default_factory=list)
    spent_before: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    creation_order: int | None = Field(default=None, ge=1)


class JobStore:
    def __init__(self, root: Path, *, project_cost: Callable[[str], float] | None = None):
        self.root = root
        if root.is_symlink():
            raise ServiceError(500, "invalid_storage", "jobId", "任务目录无效。")
        root.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self._listeners: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}
        self.records = self._read_history()
        self._next_order = (
            max((r.creation_order or 0 for r in self.records.values()), default=0) + 1
        )
        # 启动时没有运行线程。先剔除超出窗口的历史，避免用已被清理的后继作业对账。
        self._trim(restoring=True)
        self._restore(project_cost)

    def _read_history(self) -> dict[str, JobRecord]:
        history: list[tuple[int, Path]] = []
        for path in self.root.glob("*.json"):
            try:
                info = path.lstat()
            except OSError:
                continue
            if S_ISREG(info.st_mode):
                history.append((info.st_mtime_ns, path))
        records: dict[str, JobRecord] = {}
        for _, path in sorted(history):
            try:
                UUID(path.stem)
                item = JobRecord.model_validate_json(
                    checked_path(self.root, path.name).read_bytes()
                )
            except (ValueError, OSError, ServiceError):
                # 单条损坏历史不阻断应用，更不能据此自动补跑付费任务。
                continue
            if item.snapshot.job_id == path.stem:
                records[path.stem] = item
        # 旧记录以原有的文件顺序展示，费用对账只依赖持久化的创建序号。
        return dict(sorted(records.items(), key=lambda pair: pair[1].creation_order or 0))

    def _restore(self, project_cost: Callable[[str], float] | None) -> None:
        later_baselines: dict[str, float] = {}
        for item in reversed(self.records.values()):
            project_id = item.snapshot.project_id
            interrupted = item.snapshot.state not in TERMINAL
            if interrupted:
                self._mark_interrupted(item, later_baselines.get(project_id), project_cost)
            if item.creation_order is not None and item.spent_before is not None:
                later_baselines[project_id] = item.spent_before
            if interrupted or len(item.events) > 2000:
                item.events = item.events[-2000:]
                try:
                    self._save(item)
                except (OSError, ServiceError):
                    # 书架可继续使用，下一次启动仍可按创建顺序恢复这条历史。
                    pass

    @staticmethod
    def _mark_interrupted(
        item: JobRecord,
        later_baseline: float | None,
        project_cost: Callable[[str], float] | None,
    ) -> None:
        snapshot = item.snapshot
        snapshot.state = "interrupted"
        snapshot.last_seq += 1
        expense = "费用以中断前记录为准，可能未包含最后的调用。"
        if item.spent_before is not None and item.creation_order is not None:
            try:
                # 后续作业开始时已经记下当时的总额，可限定上次作业的费用窗口。
                end = later_baseline
                if end is None and project_cost is not None:
                    end = project_cost(snapshot.project_id)
                if end is not None:
                    spent = end - item.spent_before
                    if math.isfinite(spent) and spent >= snapshot.spent_yuan:
                        snapshot.spent_yuan = spent
                        expense = "已按作品调用记录恢复本次估算费用。"
            except (OSError, ValueError, TypeError, AttributeError, ServiceError):
                # 作品不可读时保留已经发布过的金额和任务历史。
                pass
        snapshot.message = f"上次运行意外中断，已保存的产物保留。{expense}请重新报价后再运行。"

    def _save(self, item: JobRecord) -> None:
        path = checked_path(self.root, f"{item.snapshot.job_id}.json")
        atomic_write(path, item.model_dump_json(by_alias=False).encode("utf-8"))

    def _trim(self, *, restoring: bool = False) -> None:
        for key in list(self.records):
            if len(self.records) <= _HISTORY_LIMIT:
                break
            if restoring or self.records[key].snapshot.state in TERMINAL:
                del self.records[key]
                try:
                    checked_path(self.root, f"{key}.json").unlink(missing_ok=True)
                except (OSError, ServiceError):
                    # 历史清理与新任务登记独立，旧文件无法删除时仍限制内存记录数量。
                    pass

    def get(self, job_id: str) -> JobRecord:
        with self.lock:
            if job_id not in self.records:
                raise ServiceError(404, "job_not_found", "jobId", "未找到这次任务。")
            return self.records[job_id].model_copy(deep=True)

    def confirmed_snapshot(
        self, request_id: str, project_id: str, quote_id: str, force: bool
    ) -> JobSnapshot | None:
        with self.lock:
            item = next((r for r in self.records.values() if r.request_id == request_id), None)
            if item is None:
                return None
            check_binding(item, project_id, quote_id, force)
            return item.snapshot.model_copy(deep=True)

    def add(self, item: JobRecord) -> None:
        with self.lock:
            item = item.model_copy(deep=True, update={"creation_order": self._next_order})
            self._save(item)
            self._next_order += 1
            self.records[item.snapshot.job_id] = item
            self._trim()

    def update(self, job_id: str, event_type: str, **changes) -> JobSnapshot:
        with self.lock:
            item = self.get(job_id)
            snapshot = item.snapshot
            for key, value in changes.items():
                setattr(snapshot, key, value)
            snapshot.last_seq += 1
            event = JobEvent(
                job_id=job_id,
                seq=snapshot.last_seq,
                type=event_type,
                snapshot=snapshot.model_copy(deep=True),
            )
            item.events = [*item.events, event][-2000:]
            self._save(item)
            self.records[job_id] = item
            self._notify(job_id)
            return snapshot.model_copy(deep=True)

    def _notify(self, job_id: str) -> None:
        for loop, signal in self._listeners.get(job_id, set()):
            try:
                loop.call_soon_threadsafe(signal.set)
            except RuntimeError:
                pass  # 已退出的订阅不能打断生成任务。

    def interrupt_in_memory(self, job_id: str) -> None:
        """磁盘故障时仍通知订阅者；持久化的未完成任务会在重启时转为中断。"""
        with self.lock:
            snapshot = self.records[job_id].snapshot
            snapshot.state = "interrupted"
            snapshot.last_seq += 1
            snapshot.message = "任务记录写入失败，运行已中断，请检查存储空间。"
            self._notify(job_id)

    def messages(self, job_id: str, after_seq: int):
        with self.lock:
            item = self.get(job_id)
            snapshot = item.snapshot
            first = item.events[0].seq if item.events else snapshot.last_seq + 1
            latest = item.events[-1].seq if item.events else -1
            if after_seq < first - 1 or after_seq > snapshot.last_seq or latest < snapshot.last_seq:
                return [JobSnapshotMessage(snapshot=snapshot)]
            return [JobEventMessage(event=e) for e in item.events if e.seq > after_seq]

    def subscribe(self, job_id: str, loop, signal) -> None:
        with self.lock:
            self.get(job_id)
            self._listeners.setdefault(job_id, set()).add((loop, signal))

    def unsubscribe(self, job_id: str, loop, signal) -> None:
        with self.lock:
            listeners = self._listeners.get(job_id, set())
            listeners.discard((loop, signal))
            if not listeners:
                self._listeners.pop(job_id, None)

    @property
    def subscriber_count(self) -> int:
        with self.lock:
            return sum(map(len, self._listeners.values()))
