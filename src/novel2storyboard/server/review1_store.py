"""复用核心写入语义，但审核变更只在内存暂存，由上层整组发布。"""

import json
from pathlib import Path
from typing import Any

from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.server.snapshot_store import ARTIFACT_KEY, SnapshotStore
from novel2storyboard.server.storage import REVIEW1_FILE


class Review1WriteStore(SnapshotStore):
    """调用方持有作品占用后捕获；本对象不写真实目录，也不自行获取锁。"""

    def __init__(self, source: RunStore):
        # 捕获状态、父目录和调用费用前统一拒绝链接，包含悬空链接。
        if source.root.is_symlink() or any(p.is_symlink() for p in source.root.rglob("*")):
            raise ValueError("作品目录包含不支持的符号链接。")
        super().__init__(source)
        self.root = source.root
        self._state_path = self.root / "state.json"
        self._before_files = self.files.copy()
        self._before_states = self._load_states()

    def _write_text(self, path: Path, text: str) -> None:
        relative = path.relative_to(self.root).as_posix()
        if not REVIEW1_FILE.fullmatch(relative):
            raise ValueError("审核暂存只能修改审核点 1 产物。")
        self.files[relative.removesuffix(".json")] = text

    def record_call(self, key: str, record: dict[str, Any]) -> None:
        raise ValueError("审核暂存不能新增模型调用记录。")

    def changes(self) -> dict[Path, bytes]:
        """只导出发生变化的白名单文件；状态单独序列化，避免漏掉核心状态更新。"""
        if self._before_files.keys() - self.files.keys():
            raise ValueError("审核暂存不能删除整份产物。")
        changes: dict[Path, bytes] = {}
        for key, text in self.files.items():
            if self._before_files.get(key) == text:
                continue
            if not REVIEW1_FILE.fullmatch(f"{key}.json"):
                raise ValueError("审核暂存包含不允许发布的产物。")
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
