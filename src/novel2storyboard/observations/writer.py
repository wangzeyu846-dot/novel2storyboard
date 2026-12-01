"""失败只返回固定状态；一次调用不重试，成功后至多补一条缺口记录。"""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal, Protocol
from uuid import uuid4

from . import files
from .models import Event, encode_event, parse_event
from .reader import decode_event
from .types import MAX_COUNT, GapReason


@dataclass(frozen=True)
class WriteResult:
    status: Literal["stored", "duplicate", "conflict", "invalid", "unavailable", "disabled"]


class Recorder(Protocol):
    @property
    def incomplete(self) -> bool: ...

    def record(self, data: object) -> WriteResult: ...


class NullRecorder:
    incomplete = False

    def record(self, data: object) -> WriteResult:
        return WriteResult("disabled")


DEFAULT_RECORDER: Recorder = NullRecorder()


class ObservationWriter:
    def __init__(self, root: Path, project_id: str):
        self.root = root
        self.project_id = project_id
        self.incomplete = False
        self._dropped = 0
        self._reason: GapReason = "storage_failure"
        self._context: tuple[str, str, str] | None = None
        self._pending_gap: Event | None = None
        self._lock = Lock()

    def _gap(self, reason: GapReason) -> None:
        self.incomplete = True
        if self._context is None:
            return
        self._reason = "mixed_failures" if self._dropped and self._reason != reason else reason
        self._dropped = min(self._dropped + 1, MAX_COUNT)

    def record(self, data: object) -> WriteResult:
        # 不等待另一个写入者，也不让记录器成为业务锁。
        if not self._lock.acquire(blocking=False):
            self.incomplete = True
            return WriteResult("unavailable")
        try:
            return self._record(data)
        finally:
            self._lock.release()

    def _record(self, data: object) -> WriteResult:
        try:
            if not files.valid_identifier(self.project_id):
                raise ValueError("非法作品标识")
            event = parse_event(data)
            if event.project_id != self.project_id:
                raise ValueError("事件作品不一致")
        except (ValueError, TypeError, RecursionError):
            # 不可信输入无法归属会话，只保留内存提示，不伪造缺口来源。
            self.incomplete = True
            return WriteResult("invalid")
        context = (event.source, event.recording_session_id, event.producer_version)
        if self._context is None:
            self._context = context
        if self._context != context:
            self.incomplete = True
            return WriteResult("invalid")
        try:
            content = encode_event(event)
        except (ValueError, TypeError, RecursionError):
            self._gap("invalid_event")
            return WriteResult("invalid")
        try:
            with files.event_directory(self.root, self.project_id, create=True) as parent:
                result = self._store(parent, event, content)
                if result.status == "conflict":
                    self._gap("id_conflict")
                if self._dropped or self._pending_gap is not None:
                    self._flush_gap(parent)
                return result
        except (OSError, ValueError, TypeError, RecursionError):
            self._gap("storage_failure")
            return WriteResult("unavailable")

    @staticmethod
    def _existing(parent: int, event: Event, content: bytes) -> WriteResult:
        previous = decode_event(files.read_file(parent, event.event_id + ".json"))
        return WriteResult("duplicate" if encode_event(previous) == content else "conflict")

    def _store(self, parent: int, event: Event, content: bytes) -> WriteResult:
        try:
            return self._existing(parent, event, content)
        except FileNotFoundError:
            pass
        try:
            files.publish(parent, event.event_id + ".json", content)
        except FileExistsError:
            # 两个进程均看到不存在时，只有排他改名胜出者能发布。
            return self._existing(parent, event, content)
        return WriteResult("stored")

    def _flush_gap(self, parent: int) -> None:
        source, session, version = self._context
        try:
            if self._pending_gap is None:
                self._pending_gap = parse_event(
                    {
                        "schemaVersion": 1,
                        "eventType": "recording_gap",
                        "eventId": str(uuid4()),
                        "projectId": self.project_id,
                        "occurredAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                        "producerVersion": version,
                        "source": source,
                        "recordingSessionId": session,
                        "reason": self._reason,
                        "droppedCount": self._dropped,
                    }
                )
                self._dropped = 0
                self._reason = "storage_failure"
            # 缺口可能已改名但目录刷盘失败；保留相同 ID/内容供下次去重。
            gap = self._pending_gap
            result = self._store(parent, gap, encode_event(gap))
            if result.status in {"stored", "duplicate"}:
                self._pending_gap = None
        except (OSError, ValueError, TypeError, RecursionError):
            # 原事件已经发布，缺口写入失败不能改变它的返回结果。
            self.incomplete = True
