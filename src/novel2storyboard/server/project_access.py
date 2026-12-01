"""同作品读写协调，后续运行任务持有同一写占用直到结束。"""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

from novel2storyboard.server.errors import ServiceError

EXAMPLE_ID = "example-webnovel"


class ProjectAccess:
    def __init__(self) -> None:
        self._guard = Lock()
        self._locks: dict[str, Lock] = {}

    def _lock(self, project_id: str) -> Lock:
        with self._guard:
            return self._locks.setdefault(project_id, Lock())

    @contextmanager
    def read(self, project_id: str) -> Iterator[bool]:
        """False 表示正在写入，调用者必须使用最后完整快照，不能读半成品。"""
        lock = self._lock(project_id)
        acquired = lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                lock.release()

    @contextmanager
    def write(self, project_id: str) -> Iterator[None]:
        if project_id == EXAMPLE_ID:
            raise ServiceError(
                403, "read_only_example", "projectId", "示例作品只供浏览，不能修改或运行。"
            )
        lock = self._lock(project_id)
        if not lock.acquire(blocking=False):
            raise ServiceError(409, "project_busy", "projectId", "作品正在处理中，请结束后再修改。")
        try:
            yield
        finally:
            lock.release()
