"""开始与查证共用同一份确认绑定。"""

from dataclasses import dataclass, field
from threading import Event
from typing import TYPE_CHECKING
from uuid import uuid4

from novel2storyboard.server.errors import ServiceError

if TYPE_CHECKING:
    from novel2storyboard.server.job_store import JobRecord


@dataclass
class Attempt:
    project_id: str
    quote_id: str
    force: bool
    job_id: str = field(default_factory=lambda: str(uuid4()))
    ready: Event = field(default_factory=Event)
    done: Event = field(default_factory=Event)
    stop: Event = field(default_factory=Event)
    error: ServiceError | None = None


def check_binding(item: "Attempt | JobRecord", project_id: str, quote_id: str, force: bool) -> None:
    bound_project = item.project_id if isinstance(item, Attempt) else item.snapshot.project_id
    if (bound_project, item.quote_id, item.force) != (project_id, quote_id, force):
        raise ServiceError(
            409, "request_conflict", "requestId", "此请求编号已绑定另一次确认，请查询原任务。"
        )
