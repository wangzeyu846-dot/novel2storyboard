"""随包示例以校验过的快照提供读取，状态预览只保留在内存。"""

import hashlib
import json
import re
import tomllib
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    POINTS,
    SETTINGS,
    SOURCE,
    ArtifactError,
    RunStore,
    UnitState,
    board_key,
    pristine_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2, stage1_keys
from novel2storyboard.schema import ProjectSettings
from novel2storyboard.schema.common import StrictModel
from novel2storyboard.server.models import AdaptationParameters, ProjectSummary

EXAMPLE_ID = "example-webnovel"
MANIFEST = "manifest.json"
PUBLIC_CONFIG = "public-config.toml"
_REQUIRED_FILES = {
    PUBLIC_CONFIG,
    "state.json",
    *(f"{key}.json" for key in (SOURCE, SETTINGS, BIBLE, PLAN, POINTS, BIBLE_DRAFT, PLAN_DRAFT)),
}
_UNIT_FILE = re.compile(r"n1/ch[0-9]+\.json|n4/E[0-9]+\.json|n5/E[0-9]+(?:\.pristine)?\.json")


class ExampleManifest(StrictModel):
    format_version: Literal[1] = 1
    name: str
    updated_at: str
    source_run: Literal["webnovel_dur", "webnovel"]
    source_sha256: str
    source_artifacts_sha256: str
    artifact_versions: dict[str, str]
    prompt_versions: dict[str, str]
    included_episodes: list[str]
    omitted_episodes: list[str]
    degraded_episodes: list[str]
    limitations: list[str]
    prepare_command: str
    files: dict[str, str]


def artifact_keys(source: Source, episode_ids: list[str]) -> list[str]:
    return [
        SOURCE,
        SETTINGS,
        *stage1_keys(source),
        BIBLE,
        PLAN,
        POINTS,
        *(
            key
            for eid in episode_ids
            for key in (script_key(eid), board_key(eid), pristine_key(eid))
        ),
    ]


class _ExampleStore(RunStore):
    def __init__(self, directory: Path, texts: dict[str, str], states: dict[str, UnitState]):
        super().__init__(directory)
        self._texts = texts
        self._states = deepcopy(states)

    def exists(self, key: str) -> bool:
        return key in self._texts

    def read_text(self, key: str) -> str:
        if key not in self._texts:
            raise ArtifactError("示例未收录这份产物。")
        return self._texts[key]

    def _load_states(self) -> dict[str, UnitState]:
        return deepcopy(self._states)

    def _save_states(self, states: dict[str, UnitState]) -> None:
        self._states = deepcopy(states)

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        raise PermissionError("示例作品产物为只读。")

    def total_cost(self) -> float:
        # 运行目录中没有调用记录，作品摘要由 ExampleProject 标明费用不可用。
        return 0.0


def _verified_files(directory: Path) -> tuple[ExampleManifest, dict[str, bytes]]:
    paths = list(directory.rglob("*"))
    if directory.is_symlink() or any(path.is_symlink() for path in paths):
        raise ValueError("示例资源不能包含符号链接。")
    files = {path.relative_to(directory).as_posix(): path for path in paths if path.is_file()}
    if MANIFEST not in files:
        raise ValueError("示例资源缺少清单。")
    manifest = ExampleManifest.model_validate_json(files.pop(MANIFEST).read_bytes())
    if (
        files.keys() != manifest.files.keys()
        or not _REQUIRED_FILES.issubset(files)
        or any(not _UNIT_FILE.fullmatch(name) for name in files.keys() - _REQUIRED_FILES)
    ):
        raise ValueError("示例资源与清单白名单不符。")
    payload = {name: path.read_bytes() for name, path in files.items()}
    if any(
        hashlib.sha256(data).hexdigest() != manifest.files[name] for name, data in payload.items()
    ):
        raise ValueError("示例资源与清单指纹不符。")
    return manifest, payload


class ExampleProject:
    def __init__(self, directory: Path):
        self.directory = directory
        manifest, files = _verified_files(directory)
        # 原 bytes 已通过白名单与摘要校验，导出复用它们，不重新访问安装资源。
        self.original_files = MappingProxyType(files.copy())
        self.manifest = manifest.model_dump()
        self.included_episodes = set(manifest.included_episodes)
        self.config = PipelineConfig.model_validate(tomllib.loads(files[PUBLIC_CONFIG].decode()))
        self._states = {
            key: UnitState.model_validate(state)
            for key, state in json.loads(files["state.json"]).items()
        }
        self._texts = {
            path.removesuffix(".json"): data.decode("utf-8")
            for path, data in files.items()
            if path not in {"state.json", PUBLIC_CONFIG}
        }
        store = self.store()
        source = store.read(SOURCE, Source)
        settings = store.read(SETTINGS, ProjectSettings)
        episodes = Stage2.load(store).episode_ids()
        expected = set(artifact_keys(source, manifest.included_episodes))
        degraded = [
            eid for eid in manifest.included_episodes if store.state(board_key(eid)).degraded
        ]
        if (
            set(self._texts) != expected
            or self._states.keys() != expected
            or manifest.included_episodes + manifest.omitted_episodes != episodes
            or len(manifest.included_episodes) != len(self.included_episodes)
            or not 1 <= len(self.included_episodes) <= 3
            or degraded != manifest.degraded_episodes
            or not review1_is_current(store)
        ):
            raise ValueError("示例产物、状态或剧集记录不完整。")
        self.parameters = AdaptationParameters(
            duration_sec=self.config.targets.duration_sec,
            shots=self.config.targets.shots,
            aspect_ratio=settings.aspect_ratio,
            max_cost_per_run=self.config.max_cost_per_run,
        )
        self.summary = ProjectSummary(
            project_id=EXAMPLE_ID,
            name=manifest.name,
            is_example=True,
            read_only=True,
            chapter_count=len(source.chapters),
            episode_count=len(episodes),
            stage="review2",
            stage_label="只读示例 · 审核点 2",
            spent_yuan=None,
            cost_source="unavailable",
            updated_at=manifest.updated_at,
        )

    def store(self) -> RunStore:
        return _ExampleStore(self.directory, self._texts, self._states)
