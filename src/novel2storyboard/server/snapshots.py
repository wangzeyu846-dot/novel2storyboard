"""桌面只读服务：完整产物快照与任务边界同步，不从界面层导入。"""

import re
from dataclasses import asdict, dataclass
from threading import RLock

from novel2storyboard.pipeline.config import PipelineConfig, load_config
from novel2storyboard.pipeline.gates import reopen_edited_boards
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.review import recheck_review1
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import (
    BIBLE,
    PLAN,
    PLAN_DRAFT,
    SOURCE,
    ArtifactError,
    RunStore,
    script_key,
)
from novel2storyboard.schema import StoryBible
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import AdaptationParameters, ProjectSummary
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.project_summary import summarize
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.read_models import AvailableEpisode, Review1Snapshot, SourceSnapshot
from novel2storyboard.server.review1_targets import review1_issues
from novel2storyboard.server.shot_models import AvailableScript, UnavailableSnapshot
from novel2storyboard.server.snapshot_checks import check_artifacts, clean_diagnostics
from novel2storyboard.server.snapshot_overview import build_overview
from novel2storyboard.server.snapshot_store import SnapshotStore
from novel2storyboard.server.views.episode import (
    NEED_REVIEW1,
    NOT_GENERATED,
    display_names,
    episode_view,
)
from novel2storyboard.server.views.review1 import review1_view

READ_ERRORS = (ArtifactError, ValueError, TypeError, KeyError, AttributeError, RecursionError)


@dataclass(frozen=True)
class Captured:
    store: RunStore
    source: Source
    config: PipelineConfig
    project: ProjectSummary
    parameters: AdaptationParameters
    included: set[str] | None = None


class SnapshotService:
    def __init__(self, projects: ProjectService, jobs):
        self.projects = projects
        self.jobs = jobs
        self._cache: dict[str, Captured | None] = {}
        self._guard = RLock()
        projects.on_change = self.publish_locked
        projects.on_remove = self.remove
        jobs.on_boundary = self.publish_locked
        for record in projects.index.read().projects:
            with projects.access.read(record.project_id) as readable:
                if readable:
                    self.publish_locked(record.project_id)

    def remove(self, project_id: str) -> None:
        with self._guard:
            self._cache.pop(project_id, None)

    def _capture(self, project_id: str) -> Captured:
        record = self.projects.index.record(project_id)
        _, parameters = self.projects._refresh(record)
        directory = self.projects.index.directory(record)
        config = load_config(directory / "n2s.toml")
        store = SnapshotStore(RunStore(directory))
        check_artifacts(store)
        source = store.read(SOURCE, Source)
        reopen_edited_boards(store)
        refresh_staleness(store, source, config)
        return Captured(store, source, config, summarize(record, store), parameters)

    def publish_locked(self, project_id: str) -> None:
        """调用方已持有作品占用；读取故障不得把已完成的付费产物改判失败。"""
        try:
            data = self._capture(project_id)
        except Exception:  # noqa: BLE001 — 缓存故障只在读取边界返回固定问题。
            data = None
        with self._guard:
            self._cache[project_id] = data

    def _get(self, project_id: str) -> Captured:
        if project_id == EXAMPLE_ID and self.projects.example is not None:
            example = self.projects.example
            try:
                store = example.store()
                return Captured(
                    store,
                    store.read(SOURCE, Source),
                    example.config,
                    example.summary,
                    example.parameters,
                    example.included_episodes,
                )
            except READ_ERRORS:
                raise self.projects._unreadable_error() from None
        # 移除后即使内存仍留旧副本也不能再次访问。
        self.projects.index.record(project_id)
        with self.projects.access.read(project_id) as readable:
            if readable:
                self.publish_locked(project_id)
            with self._guard:
                data = self._cache.get(project_id)
        if data is None:
            raise self.projects._unreadable_error()
        return data

    def overview(self, project_id: str):
        data = self._get(project_id)
        return self.overview_from(data)

    def overview_from(self, data: Captured):
        """写服务使用同一份暂存内容构建响应，不能重新获取作品占用或旧缓存。"""
        project_id = data.project.project_id
        job = self.jobs.current(project_id)
        try:
            result = build_overview(
                data.store,
                data.source,
                data.project,
                data.parameters,
                job,
                busy=self.jobs.quotes.is_busy(),
                included_episodes=data.included,
            )
            return type(result).model_validate(clean_diagnostics(result.model_dump(by_alias=False)))
        except READ_ERRORS:
            raise self.projects._unreadable_error() from None

    def source(self, project_id: str) -> SourceSnapshot:
        return SourceSnapshot.model_validate(self._get(project_id).source)

    def review1(self, project_id: str) -> Review1Snapshot:
        data = self._get(project_id)
        return self.review1_from(data)

    def review1_from(self, data: Captured) -> Review1Snapshot:
        try:
            checked = recheck_review1(data.store, data.source, data.config)
            view = review1_view(data.store, data.source, data.config, checked=checked)
            payload = asdict(view)
            payload["issues"] = review1_issues(view.issues, checked[0])
            return Review1Snapshot(read_only=data.project.read_only, **clean_diagnostics(payload))
        except ServiceError:
            raise
        except READ_ERRORS:
            raise self.projects._unreadable_error() from None

    @staticmethod
    def _episode_check(data: Captured, episode_id: str) -> UnavailableSnapshot | None:
        if not re.fullmatch(r"E\d{2,}", episode_id):
            raise ServiceError(422, "invalid_episode_id", "episodeId", "集编号无效。")
        ids = set()
        for plan_key in (PLAN, PLAN_DRAFT):
            if data.store.exists(plan_key):
                ids.update(e.episode_id for e in data.store.read(plan_key, EpisodePlan).episodes)
        if ids and episode_id not in ids:
            raise ServiceError(404, "episode_not_found", "episodeId", "分集计划中没有这一集。")
        if data.store.exists(PLAN):
            formal_ids = {e.episode_id for e in data.store.read(PLAN, EpisodePlan).episodes}
            if episode_id not in formal_ids:
                return UnavailableSnapshot(message="这一集尚未确认审核点 1，还没有生成剧本和分镜。")
        if data.included is not None and episode_id not in data.included:
            return UnavailableSnapshot(message="示例未收录这一集的剧本和分镜。")
        return None

    def episode(self, project_id: str, episode_id: str):
        data = self._get(project_id)
        return self.episode_from(data, episode_id)

    def episode_from(self, data: Captured, episode_id: str):
        unavailable = self._episode_check(data, episode_id)
        if unavailable:
            return unavailable
        try:
            view = episode_view(data.store, episode_id, data.source, data.config)
            if isinstance(view, str):
                if view not in (NEED_REVIEW1, NOT_GENERATED):
                    raise self.projects._unreadable_error()
                return UnavailableSnapshot(message=view)
            return AvailableEpisode(
                read_only=data.project.read_only,
                episode_id=episode_id,
                **clean_diagnostics(asdict(view)),
            )
        except ServiceError:
            raise
        except READ_ERRORS:
            raise self.projects._unreadable_error() from None

    def script(self, project_id: str, episode_id: str):
        data = self._get(project_id)
        unavailable = self._episode_check(data, episode_id)
        if unavailable:
            return unavailable
        if not data.store.exists(script_key(episode_id)):
            return UnavailableSnapshot(message="这一集的剧本尚未生成。")
        try:
            script = data.store.read(script_key(episode_id), Script)
            return AvailableScript(
                character_names=display_names(data.store.read(BIBLE, StoryBible)),
                script=clean_diagnostics(script.model_dump(mode="json")),
            )
        except READ_ERRORS:
            raise self.projects._unreadable_error() from None
