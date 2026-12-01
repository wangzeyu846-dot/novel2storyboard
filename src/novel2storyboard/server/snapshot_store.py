"""读取期间使用完整内存副本，核心刷新只改副本，不改安装资源。"""

import copy
import json
import re
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from novel2storyboard.pipeline.store import ArtifactError, RunStore, UnitState

ARTIFACT_KEY = re.compile(
    r"(?:source|settings|n1/ch\d+|n2/bible_draft|n3/plan_draft|review1/(?:bible|plan|points)|n4/E\d+|n5/E\d+(?:\.pristine)?)"
)


class SnapshotStore(RunStore):
    """只在作品占用下捕获，在产物边界发布；读者不能触碰正在写的文件。"""

    def __init__(self, source: RunStore, *, include_cost: bool = True):
        super().__init__(Path("."))
        self.states = source._load_states()
        if any(not ARTIFACT_KEY.fullmatch(key) for key in self.states):
            raise ValueError("作品状态包含无效产物编号。")
        paths = [source.root / "source.json", source.root / "settings.json"]
        for folder in ("n1", "n2", "n3", "review1", "n4", "n5"):
            paths.extend((source.root / folder).glob("*.json"))
        self.files: dict[str, str] = {}
        original = {}
        for path in paths:
            key = path.relative_to(source.root).as_posix().removesuffix(".json")
            if ARTIFACT_KEY.fullmatch(key) and path.is_file():
                if path.is_symlink():
                    raise ValueError("不支持产物链接。")
                original[key] = path.read_bytes()
                self.files[key] = original[key].decode("utf-8")
        self.original_bytes = MappingProxyType(original)
        self.cost = source.total_cost() if include_cost else 0.0

    @classmethod
    def from_bytes(cls, payload: Mapping[str, bytes]) -> "SnapshotStore":
        """导出在锁内捕获一次；文本、状态与原字节均来自这份内存内容。"""
        store = cls.__new__(cls)
        RunStore.__init__(store, Path("."))
        store.states = {
            key: UnitState.model_validate(value)
            for key, value in json.loads(payload["state.json"]).items()
        }
        if any(not ARTIFACT_KEY.fullmatch(key) for key in store.states):
            raise ValueError("作品状态包含无效产物编号。")
        original = {
            name.removesuffix(".json"): data
            for name, data in payload.items()
            if name.endswith(".json") and ARTIFACT_KEY.fullmatch(name.removesuffix(".json"))
        }
        store.original_bytes = MappingProxyType(original)
        store.files = {key: data.decode("utf-8") for key, data in original.items()}
        store.cost = 0.0
        return store

    def read_bytes(self, key: str) -> bytes:
        """仅捕获时的原字节；审核暂存修改后的内容仍使用 read_text/changes。"""
        try:
            return self.original_bytes[key]
        except KeyError:
            raise ArtifactError("所需产物尚未生成。") from None

    def exists(self, key: str) -> bool:
        return key in self.files

    def read_text(self, key: str) -> str:
        try:
            return self.files[key]
        except KeyError:
            raise ArtifactError("所需产物尚未生成。") from None

    def _load_states(self) -> dict[str, UnitState]:
        return copy.deepcopy(self.states)

    def _save_states(self, states: dict[str, UnitState]) -> None:
        self.states = copy.deepcopy(states)

    def total_cost(self) -> float:
        return self.cost

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        raise RuntimeError("读取快照不能写入产物。")
