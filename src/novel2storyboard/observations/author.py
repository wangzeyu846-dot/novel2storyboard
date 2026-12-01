"""作者操作的附加观察；业务提交成功与事件写入成功彼此独立。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .author_content import Comparison, Source
from .context import uid, utc_now
from .writer import DEFAULT_RECORDER, ObservationWriter


def compare(comparison: Comparison, before: str | None) -> bool:
    return before != comparison.read()


class EmptyOperation:
    writer = DEFAULT_RECORDER
    incomplete = True

    def prepare(self) -> None:
        pass

    def committed(self) -> None:
        pass


class AuthorOperation:
    def __init__(self, root: Path, project_id: str, comparison: Comparison, source: Source):
        # 每次作者操作独立持有写入器，绝不借用生成线程的批次或写锁。
        self.writer = ObservationWriter(root, project_id)
        self.comparison = comparison
        self.operation_id = uid()
        self.common = {
            "schemaVersion": 1,
            "projectId": project_id,
            "producerVersion": "0.1.0",
            "source": source,
            "recordingSessionId": uid(),
            "operationId": self.operation_id,
            "targetKind": comparison.target_kind,
            "targetId": comparison.target_id,
            "action": comparison.action,
        }
        self.changed: bool | None = None
        self.finished = False
        self.incomplete = False
        self._emit("author_operation_started")
        self.before: str | None = None
        self.before_known = False
        try:
            self.before = comparison.read()
            self.before_known = True
        except Exception:  # noqa: BLE001 — 目标与动作已知，初值不可读不抹掉后续明确失败。
            self.incomplete = True

    def _emit(self, kind: str, *, outcome: str | None = None) -> None:
        try:
            event = {**self.common, "eventId": uid(), "eventType": kind, "occurredAt": utc_now()}
            if outcome is not None:
                event.update(
                    outcome=outcome,
                    hasContentChange=self.changed if outcome == "committed" else None,
                )
            result = self.writer.record(event)
            if result.status not in {"stored", "duplicate", "disabled"}:
                self.incomplete = True
        except Exception:  # noqa: BLE001 — 不记录异常正文，也不让观察异常覆盖业务结果。
            self.incomplete = True

    def prepare(self) -> None:
        if not self.before_known:
            return
        try:
            self.changed = compare(self.comparison, self.before)
        except Exception:  # noqa: BLE001 — 无法比较时留未知，不能虚构有变化或无变化。
            self.changed = None
            self.incomplete = True

    def committed(self) -> None:
        # operationId 在锁内为一次实际操作分配，重复完成通知不产生第二个终态。
        if not self.finished:
            self.finished = True
            if self.changed is not None:
                self._emit("author_operation_finished", outcome="committed")

    def failed(self) -> None:
        if not self.finished:
            self.finished = True
            self._emit("author_operation_finished", outcome="failed")


@contextmanager
def observe_author(
    root: Path,
    project_id: str,
    capture: Callable[[], Comparison],
    *,
    source: Source = "desktop",
) -> Iterator[AuthorOperation | EmptyOperation]:
    try:
        operation = AuthorOperation(root, project_id, capture(), source)
    except Exception:  # noqa: BLE001 — 附加观察无法启动时沿用空记录器，业务照常执行。
        operation = EmptyOperation()
    try:
        yield operation
    except Exception:
        if isinstance(operation, AuthorOperation):
            operation.failed()
        raise
    # BaseException 中断没有可靠终态，保留开始事件，不根据业务文件补造成功。
