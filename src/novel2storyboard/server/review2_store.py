"""分镜审核只在内存修改目标集，校验成功后由调用方整组发布。"""

import json
import re
from pathlib import Path
from typing import Any

from novel2storyboard.pipeline.store import RunStore, board_key
from novel2storyboard.server.snapshot_store import ARTIFACT_KEY, SnapshotStore


class Review2WriteStore(SnapshotStore):
    """调用方持有作品占用后捕获；拒绝结果必须丢弃本对象，不发布过期状态。"""

    def __init__(self, source: RunStore, episode_id: str):
        if re.fullmatch(r"E[0-9]{2,}", episode_id) is None:
            raise ValueError("分镜暂存需要有效的剧集编号。")
        # 捕获包含状态和调用费用，必须先拒绝整个目录里的链接（含悬空链接）。
        if source.root.is_symlink() or any(p.is_symlink() for p in source.root.rglob("*")):
            raise ValueError("作品目录包含不支持的符号链接。")
        super().__init__(source)
        self.root = source.root
        self._state_path = self.root / "state.json"
        self._key = board_key(episode_id)
        self._before_files = self.files.copy()
        self._before_states = self._load_states()

    def _write_text(self, path: Path, text: str) -> None:
        relative = path.relative_to(self.root).as_posix()
        if relative != f"{self._key}.json":
            raise ValueError("分镜暂存只能修改目标集的正式分镜。")
        self.files[self._key] = text

    def record_call(self, key: str, record: dict[str, Any]) -> None:
        raise ValueError("分镜暂存不能新增模型调用记录。")

    def changes(self) -> dict[Path, bytes]:
        """导出时再次限制正文范围；核心的跨集过期计算仅允许改变状态文件。"""
        if self._before_files.keys() - self.files.keys():
            raise ValueError("分镜暂存不能删除整份产物。")
        changes: dict[Path, bytes] = {}
        for key, text in self.files.items():
            if self._before_files.get(key) == text:
                continue
            if key != self._key:
                raise ValueError("分镜暂存包含不允许发布的产物。")
            changes[self.path(key)] = text.encode("utf-8")
        if self.states != self._before_states:
            if any(not ARTIFACT_KEY.fullmatch(key) for key in self.states):
                raise ValueError("作品状态包含无效产物编号。")
            payload = {
                key: state.model_dump(mode="json") for key, state in sorted(self.states.items())
            }
            changes[self._state_path] = json.dumps(payload, ensure_ascii=False, indent=2).encode(
                "utf-8"
            )
        return changes
