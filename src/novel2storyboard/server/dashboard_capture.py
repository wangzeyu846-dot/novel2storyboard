"""作品看板只捕获固定输入；不恢复、不创建目录、不保留磁盘缓存。"""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from novel2storyboard.observations import files as event_files
from novel2storyboard.observations.reader import ReadResult, decode_event
from novel2storyboard.server.dashboard_models import Metric
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.project_config import ProjectMetadata
from novel2storyboard.server.project_index import ProjectRecord, validate_id

if TYPE_CHECKING:
    from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.snapshot_store import ARTIFACT_KEY

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 10_000
MAX_PROJECTS = 1000
REQUIRED = {"state.json", "source.json", "settings.json", "project.json", "n2s.toml"}
FOLDERS = ("n1", "n2", "n3", "review1", "n4", "n5", "calls")
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY


class CaptureError(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Inputs:
    payload: dict[str, bytes]
    observations: ReadResult


@contextmanager
def directory(path: Path) -> Iterator[int]:
    """每个祖先也用目录句柄打开，避免检查后被替换成符号链接。"""
    if not path.is_absolute() or ".." in path.parts or len(path.parts) > 64:
        raise CaptureError("unsafe")
    fd = os.open(path.anchor, FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read_file(parent: int, name: str, budget: list[int], limit: int = MAX_FILE_BYTES) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise CaptureError("unsafe")
        limit = min(limit, MAX_FILE_BYTES)
        if before.st_size > limit or budget[1] + before.st_size > MAX_TOTAL_BYTES:
            raise CaptureError("too_large")
        data = bytearray()
        while len(data) <= before.st_size:
            chunk = os.read(fd, min(1024 * 1024, before.st_size + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != before.st_size or event_files.fingerprint(
            before
        ) != event_files.fingerprint(os.fstat(fd)):
            raise CaptureError("changed")
        budget[1] += len(data)
        return bytes(data)
    finally:
        os.close(fd)


def _entries(parent: int, budget: list[int], folders: tuple[str, ...] = ()) -> Iterator[str]:
    with os.scandir(parent) as entries:
        for entry in entries:
            budget[0] += 1
            if budget[0] > MAX_ENTRIES:
                raise CaptureError("too_large")
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                if entry.name not in folders:
                    raise CaptureError("unsafe")
            elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise CaptureError("unsafe")
            else:
                budget[2] += info.st_size
                if info.st_size > MAX_FILE_BYTES or budget[2] > MAX_TOTAL_BYTES:
                    raise CaptureError("too_large")
            yield entry.name


def _stamp(parent: int) -> bytes:
    return repr(event_files.fingerprint(os.fstat(parent))).encode("ascii")


def read_tree(path: Path) -> dict[str, bytes]:
    """只扫描固定一层目录；目录、文件数量与累计字节均有上限。"""
    payload, budget = {}, [0, 0, 0]
    with directory(path) as parent:
        before = _stamp(parent)
        names = set(_entries(parent, budget, FOLDERS))
        if not REQUIRED <= names:
            raise CaptureError("unreadable")
        for name in sorted(REQUIRED):
            payload[name] = _read_file(parent, name, budget)
        for folder in FOLDERS:
            if folder not in names:
                continue
            fd = os.open(folder, FLAGS, dir_fd=parent)
            try:
                stamp = _stamp(fd)
                for name in _entries(fd, budget):
                    key = f"{folder}/{name}"
                    if folder == "calls" or (
                        name.endswith(".json") and ARTIFACT_KEY.fullmatch(key[:-5])
                    ):
                        payload[key] = _read_file(fd, name, budget)
                if stamp != _stamp(fd):
                    raise CaptureError("changed")
                payload[f"@{folder}"] = stamp
            finally:
                os.close(fd)
        if before != _stamp(parent):
            raise CaptureError("changed")
        payload["@root"] = before
    return payload


def _event_payload(root: Path, project_id: str) -> dict[str, bytes] | None:
    opened = False
    try:
        with event_files.event_directory(root, project_id) as parent:
            opened = True
            before, budget, payload = _stamp(parent), [0, 0, 0], {}
            for name in _entries(parent, budget):
                if budget[0] > event_files.MAX_EVENTS:
                    raise CaptureError("too_large")
                payload[name] = _read_file(parent, name, budget, event_files.MAX_EVENT_BYTES)
                if budget[1] > event_files.MAX_TOTAL_BYTES:
                    raise CaptureError("too_large")
            if before != _stamp(parent):
                raise CaptureError("changed")
            payload["@root"] = before
            return payload
    except FileNotFoundError:
        if opened:
            raise CaptureError("changed") from None
        return None


def _events(payload: dict[str, bytes] | None, project_id: str) -> ReadResult:
    if payload is None:
        return ReadResult("unrecorded")
    events, invalid = [], 0
    for name, content in payload.items():
        if name == "@root":
            continue
        try:
            if not name.endswith(".json") or not event_files.valid_identifier(name[:-5]):
                raise ValueError
            event = decode_event(content)
            if event.event_id != name[:-5] or event.project_id != project_id:
                raise ValueError
            events.append(event)
        except (ValueError, TypeError, RecursionError):
            invalid += 1
    partial = invalid or any(e.event_type == "recording_gap" for e in events)
    return ReadResult("partial" if partial else "ok" if events else "empty", tuple(events), invalid)


def _index_bytes(root: Path) -> bytes | None:
    try:
        with directory(root) as parent:
            return _read_file(parent, "projects.json", [0, 0])
    except FileNotFoundError:
        return None


def shelf(projects: ProjectService) -> tuple[ProjectRecord, ...]:
    with projects.index.lock:
        before = _index_bytes(projects.root)
        records = projects.index.read(read_only=True).projects
        if len(records) > MAX_PROJECTS:
            raise CaptureError("too_large")
        if before != _index_bytes(projects.root):
            raise CaptureError("changed")
        return tuple(records)


def capture(projects: ProjectService, project_id: str) -> Inputs:
    validate_id(project_id)
    with projects.access.read(project_id) as readable:
        if not readable:
            raise CaptureError("busy")
        with projects.index.lock:
            index_before = _index_bytes(projects.root)
            record = projects.index.record(project_id, read_only=True)
            path = projects.root / record.run_dir
            payload = read_tree(path)
            observations = _event_payload(projects.root, project_id)
            try:
                second = read_tree(path)
            except FileNotFoundError:
                raise CaptureError("changed") from None
            if (
                payload != second
                or observations != _event_payload(projects.root, project_id)
                or index_before != _index_bytes(projects.root)
                or projects.index.record(project_id, read_only=True) != record
            ):
                raise CaptureError("changed")
            projects.index.ensure_no_recovery()
            metadata = ProjectMetadata.model_validate_json(payload["project.json"])
            if metadata.project_id != record.project_id or metadata.name != record.name:
                raise CaptureError("unreadable")
    return Inputs(payload, _events(observations, project_id))


def reason(error: Exception) -> str:
    if isinstance(error, CaptureError):
        return error.reason
    if isinstance(error, ServiceError):
        code = error.issues[0].code
        return {
            "project_not_found": "not_found",
            "export_recovery_required": "recovery_required",
            "invalid_index": "invalid_index",
        }.get(code, "unsafe")
    if isinstance(error, OSError) and error.errno in {errno.ELOOP, errno.ENOTDIR}:
        return "unsafe"
    return "unreadable"


def metric(
    value: float | None,
    *,
    denominator: int | None = None,
    unknown: int | None = 0,
    known: int | None = None,
    unit: str = "集",
) -> Metric:
    state = "partial" if unknown is None or unknown else "ok"
    count = known if known is not None else value or 0
    if value is None or (not count and (unknown is None or unknown > 0)):
        state, value = "unknown", None
    return Metric(
        value=value,
        numerator=value,
        denominator=denominator,
        known_count=count,
        unknown_count=unknown,
        state=state,
        unit=unit,
        source="本次只读作品快照",
        note="当前可读材料的状态；未知集未被当作未生成或未确认。",
    )


def ratio(numerator: int, denominator: int, unknown: int | None = 0) -> Metric:
    item = metric(
        numerator / denominator if denominator else None,
        denominator=denominator,
        unknown=unknown,
        known=denominator,
        unit="比例",
    )
    return replace(
        item,
        numerator=numerator,
        calculation="ratio",
        state=item.state if denominator or unknown != 0 else "empty",
    )
