"""统一的切章预览缓存；客户端只拿统计和短期 ID，不能指定作品目录。"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from novel2storyboard.pipeline.nodes.n0_preprocess import Source, SourceError, preprocess
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import ChapterPreview, ImportPreview

MAX_IMPORT_BYTES = 10 * 1024 * 1024
PREVIEW_SECONDS = 600


@dataclass(frozen=True)
class PreviewEntry:
    text: str
    source: Source
    expires: float


class PreviewCache:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._entries: dict[str, PreviewEntry] = {}
        self._lock = Lock()

    def preview(self, text: str | bytes, display_name: str | None = None) -> ImportPreview:
        try:
            raw = text.encode("utf-8") if isinstance(text, str) else text
            if len(raw) > MAX_IMPORT_BYTES:
                raise ServiceError(413, "import_too_large", "text", "小说正文不能超过 10 MiB。")
            decoded = raw.decode("utf-8-sig")
        except UnicodeError:
            raise ServiceError(
                422, "invalid_encoding", "text", "请使用 UTF-8 编码的小说文本。"
            ) from None
        try:
            source = preprocess(decoded)
        except SourceError:
            raise ServiceError(
                422, "empty_source", "text", "原文没有正文，请检查空白或只有章标题的内容。"
            ) from None
        with self._lock:
            self._prune()
            # 限制同时缓存的预览数量，避免持续导入使进程内存无限增长。
            if len(self._entries) >= 20:
                self._entries.pop(next(iter(self._entries)))
            preview_id = str(uuid4())
            self._entries[preview_id] = PreviewEntry(
                decoded, source, self._clock() + PREVIEW_SECONDS
            )
        chapters = [
            ChapterPreview(
                chapter=c.chapter,
                title=c.title,
                paragraph_count=len(c.paragraphs),
                char_count=c.char_count(),
            )
            for c in source.chapters
        ]
        return ImportPreview(
            preview_id=preview_id,
            display_name=display_name.replace("\\", "/").rsplit("/", 1)[-1]
            if display_name
            else None,
            chapter_count=len(chapters),
            paragraph_count=sum(c.paragraph_count for c in chapters),
            char_count=sum(c.char_count for c in chapters),
            chapters=chapters,
        )

    def get(self, preview_id: str) -> PreviewEntry:
        with self._lock:
            self._prune()
            entry = self._entries.get(preview_id)
            if entry is None:
                raise ServiceError(
                    409, "preview_expired", "previewId", "预览已失效，请重新导入并确认切章。"
                )
            return PreviewEntry(entry.text, entry.source.model_copy(deep=True), entry.expires)

    def _prune(self) -> None:
        now = self._clock()
        self._entries = {key: value for key, value in self._entries.items() if value.expires > now}
