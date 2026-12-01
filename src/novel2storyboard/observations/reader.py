"""有界只读加载；缺失、损坏、版本未知均不触发恢复或写入。"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import files
from .models import Event, parse_event


@dataclass(frozen=True)
class ReadResult:
    state: Literal["ok", "empty", "unrecorded", "partial", "unavailable"]
    events: tuple[Event, ...] = ()
    invalid_count: int = 0


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("重复 JSON 字段")
        result[key] = value
    return result


def decode_event(content: bytes) -> Event:
    return parse_event(json.loads(content.decode("utf-8"), object_pairs_hook=unique_fields))


def read_events(root: Path, project_id: str) -> ReadResult:
    try:
        with files.event_directory(root, project_id) as parent:
            before = files.fingerprint(os.fstat(parent))
            result = _capture(parent, project_id)
            if before != files.fingerprint(os.fstat(parent)):
                return ReadResult("unavailable")
            return result
    except FileNotFoundError:
        return ReadResult("unrecorded")
    except (OSError, ValueError, TypeError, RecursionError):
        return ReadResult("unavailable")


def _capture(parent: int, project_id: str) -> ReadResult:
    events, seen = [], set()
    invalid, total = 0, 0
    with os.scandir(parent) as entries:
        for index, entry in enumerate(entries):
            if index >= files.MAX_EVENTS:
                return ReadResult("unavailable")
            name = entry.name
            if not name.endswith(".json") or not files.valid_identifier(name[:-5]):
                invalid += 1
                continue
            try:
                content = files.read_file(parent, name)
                total += len(content)
                if total > files.MAX_TOTAL_BYTES:
                    return ReadResult("unavailable")
                event = decode_event(content)
                if event.project_id != project_id or event.event_id != name[:-5]:
                    raise ValueError("事件归属与文件名不一致")
                if event.event_id in seen:
                    raise ValueError("重复事件标识")
                seen.add(event.event_id)
                events.append(event)
            except (OSError, ValueError, TypeError, RecursionError):
                invalid += 1
    partial = invalid or any(event.event_type == "recording_gap" for event in events)
    state = "partial" if partial else "ok" if events else "empty"
    return ReadResult(state, tuple(sorted(events, key=lambda event: event.event_id)), invalid)
