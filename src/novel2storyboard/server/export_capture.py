"""导出独立只读入口：同次捕获，拒绝恢复、忙时旧缓存及混合版本。"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.gates import reopen_edited_boards
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import (
    BIBLE,
    PLAN,
    PLAN_DRAFT,
    POINTS,
    SETTINGS,
    SOURCE,
    ArtifactError,
)
from novel2storyboard.schema import ProjectSettings
from novel2storyboard.server import export_files
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_limits import check_export_size
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.project_config import ProjectMetadata
from novel2storyboard.server.project_summary import summarize
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.snapshot_checks import check_artifacts
from novel2storyboard.server.snapshot_overview import build_overview, plan_episode_ids
from novel2storyboard.server.snapshot_store import SnapshotStore
from novel2storyboard.server.snapshots import Captured


@dataclass(frozen=True)
class ExportCapture:
    data: Captured
    original_files: Mapping[str, bytes]
    input_fingerprint: str


def _settings(store: SnapshotStore) -> ProjectSettings:
    settings = store.read(SETTINGS, ProjectSettings)
    # 核心 Schema 为旧命令行数据保留默认值；导出不能把缺失的当前画幅猜成竖屏。
    if "aspect_ratio" not in settings.model_fields_set:
        raise ValueError("当前项目画幅缺失。")
    return settings


def _finish(data: Captured, payload: Mapping[str, bytes], stamp: str) -> ExportCapture:
    store = data.store
    formal = (BIBLE, PLAN, POINTS)
    if (
        any(store.exists(key) for key in formal) or store.keys("n4/") or store.keys("n5/")
    ) and not all(store.exists(key) for key in formal):
        raise ValueError("已生成作品的正式审核产物缺失。")
    for key, state in store.states.items():
        if (
            key.endswith(".pristine")
            and state.written_fingerprint is not None
            and not store.exists(key)
        ):
            raise ValueError("已记录的原始分镜副本缺失。")
    # 旧作品从未记录原始副本时仍沿用现有视图兼容；已记录后丢失则不能伪装正常。
    for key in (PLAN, PLAN_DRAFT):
        if store.exists(key):
            plan_episode_ids(store.read(key, EpisodePlan))
    check_artifacts(data.store)
    for key in data.store.files:
        if key.startswith("n5/"):
            eid = key.split("/")[1].removesuffix(".pristine")
            if load_episode(data.store, key).episode.episode_id != eid:
                raise ValueError("分镜与所属集不一致。")
    reopen_edited_boards(data.store)
    refresh_staleness(data.store, data.source, data.config)
    # 复用总览的分集编号、重复项及状态校验，不在导出另写一套计划规则。
    build_overview(
        data.store,
        data.source,
        data.project,
        data.parameters,
        None,
        busy=False,
        included_episodes=data.included,
    )
    originals = {
        name: content
        for name, content in payload.items()
        if name == "review1/bible.json"
        or (
            re.fullmatch(r"n5/E[0-9]{2,}\.json", name)
            and (data.included is None or name[3:-5] in data.included)
        )
    }
    return ExportCapture(data, MappingProxyType(originals), stamp)


def _example(projects: ProjectService) -> ExportCapture:
    example = projects.example
    if example is None:
        raise ServiceError(404, "project_not_found", "projectId", "未找到这部作品。")
    payload = example.original_files
    check_export_size(sum(map(len, payload.values())))
    store = SnapshotStore.from_bytes(payload)
    data = Captured(
        store,
        store.read(SOURCE, Source),
        example.config.model_copy(deep=True),
        example.summary.model_copy(deep=True),
        example.parameters.model_copy(
            deep=True, update={"aspect_ratio": _settings(store).aspect_ratio}
        ),
        set(example.included_episodes),
    )
    return _finish(data, payload, export_files.fingerprint_files(payload))


def _project(projects: ProjectService, project_id: str) -> ExportCapture:
    with projects.access.read(project_id) as readable:
        if not readable:
            raise ServiceError(409, "project_busy", "projectId", "作品正在处理中，请结束后再导出。")
        with projects.index.lock:
            projects.index.ensure_no_recovery()
            record = projects.index.record(project_id, read_only=True)
            directory = projects.index.directory(record)
            index_before = export_files.read_file(projects.root, "projects.json")
            payload = export_files.read_inputs(directory)
            stamp = export_files.fingerprint_files(payload)
            try:
                second = export_files.read_inputs(directory)
                projects.index.directory(record)
                projects.index.ensure_no_recovery()
                if (
                    stamp != export_files.fingerprint_files(second)
                    or index_before != export_files.read_file(projects.root, "projects.json")
                    or projects.index.record(project_id, read_only=True) != record
                ):
                    raise export_files.changed()
            except FileNotFoundError:
                raise export_files.changed() from None
    # 此后只处理内存，当前设置与正文都不得再次读取源文件。
    store = SnapshotStore.from_bytes(payload)
    config = PipelineConfig.model_validate(tomllib.loads(payload["n2s.toml"].decode("utf-8")))
    metadata = ProjectMetadata.model_validate_json(payload["project.json"])
    if metadata.project_id != record.project_id or metadata.name != record.name:
        raise ValueError("作品信息与索引不一致。")
    settings = _settings(store)
    parameters = AdaptationParameters(
        duration_sec=config.targets.duration_sec,
        shots=config.targets.shots,
        max_cost_per_run=config.max_cost_per_run,
        aspect_ratio=settings.aspect_ratio,
        style_note=metadata.style_note,
    )
    summary = summarize(record, store).model_copy(
        update={"spent_yuan": None, "cost_source": "unavailable"}
    )
    data = Captured(store, store.read(SOURCE, Source), config, summary, parameters)
    combined = export_files.fingerprint_files({**payload, "projects.json": index_before})
    return _finish(data, payload, combined)


def capture_export(projects: ProjectService, project_id: str) -> ExportCapture:
    try:
        return _example(projects) if project_id == EXAMPLE_ID else _project(projects, project_id)
    except ServiceError:
        raise
    except (
        ArtifactError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        raise ServiceError(
            409,
            "project_unreadable",
            "projectId",
            "作品数据无法完整读取，请检查后再导出，原文件未修改。",
        ) from None
