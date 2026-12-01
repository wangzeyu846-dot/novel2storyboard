"""报价读取上下文与内容指纹；调用方必须持有同作品写占用。"""

import hashlib
from dataclasses import dataclass

from novel2storyboard.pipeline import repair
from novel2storyboard.pipeline.config import ConfigError, PipelineConfig, load_config
from novel2storyboard.pipeline.gates import reopen_edited_boards, review1_is_current
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import (
    PLAN,
    SOURCE,
    ArtifactError,
    RunStore,
    board_key,
    fingerprint,
    script_key,
)
from novel2storyboard.pipeline.units import stage1_keys
from novel2storyboard.server.projects import ProjectService

ALLOWED_KEY_NAMES = frozenset({"DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"})


@dataclass
class QuoteContext:
    store: RunStore
    source: Source
    config: PipelineConfig
    review1_current: bool
    first_keys: list[str]
    second_keys: list[str]


def read_context(projects: ProjectService, project_id: str) -> QuoteContext:
    record = projects.index.record(project_id)
    projects._refresh(record)
    try:
        directory = projects.index.directory(record)
        store = RunStore(directory)
        source = store.read(SOURCE, Source)
        config = load_config(directory / "n2s.toml")
        # 与 runner 顺序相同，先完成确定性的状态刷新，再绑定报价指纹。
        reopen_edited_boards(store)
        refresh_staleness(store, source, config)
        projects._refresh(record)
        second = []
        if store.exists(PLAN):
            second = [
                key
                for episode in store.read(PLAN, EpisodePlan).episodes
                for key in (script_key(episode.episode_id), board_key(episode.episode_id))
            ]
        return QuoteContext(
            store, source, config, review1_is_current(store), stage1_keys(source), second
        )
    except (
        OSError,
        ArtifactError,
        ConfigError,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        # 已存在的正式文件也可能互相引用失效，不能让刷新异常越过作品隔离边界。
        raise projects._unreadable_error() from None


def content_stamp(store: RunStore) -> str:
    # 包含文件存在性、状态、配置和 pristine；只保存摘要，不把原文带入报价。
    files = []
    for path in sorted(store.root.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            files.append((path.relative_to(store.root).as_posix(), digest))
    prompts = {node: repair.load_prompt(node) for node in ("n1", "n2", "n3", "n4", "n5")}
    return fingerprint({"files": files, "prompts": prompts})
