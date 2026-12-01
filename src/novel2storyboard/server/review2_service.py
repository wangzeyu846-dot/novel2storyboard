"""分镜审核在作品占用内暂存，成功快照验证后才整组发布。"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal

from novel2storyboard.observations.author import observe_author
from novel2storyboard.observations.author_content import Source as ObservationSource
from novel2storyboard.observations.author_content import review2_comparison
from novel2storyboard.pipeline.config import ConfigError, load_config
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.gates import reopen_edited_boards
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.review import confirm_review2
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import SOURCE, RunStore, board_key, pristine_key
from novel2storyboard.schema import EpisodeDocument
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.project_index import ProjectRecord, validate_id
from novel2storyboard.server.project_summary import summarize
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.read_models import EpisodeSnapshot
from novel2storyboard.server.review2_changes import (
    delete_episode_shot,
    edit_episode_shot,
    handle_episode_shot,
)
from novel2storyboard.server.review2_errors import desktop_issues, request_issues, validate_route
from novel2storyboard.server.review2_models import ShotEditValues
from novel2storyboard.server.review2_store import Review2WriteStore
from novel2storyboard.server.snapshot_checks import check_artifacts
from novel2storyboard.server.snapshots import READ_ERRORS, Captured, SnapshotService
from novel2storyboard.server.storage import write_bundle


class Review2Service:
    def __init__(
        self,
        projects: ProjectService,
        snapshots: SnapshotService,
        *,
        observation_source: ObservationSource = "desktop",
    ):
        self.observation_source = observation_source
        self.projects = projects
        self.snapshots = snapshots

    def _capture(self, record: ProjectRecord, episode_id: str) -> Captured:
        try:
            project, parameters = self.projects._refresh(record)
            directory = self.projects.index.directory(record)
            store = Review2WriteStore(RunStore(directory), episode_id)
            check_artifacts(store)
            return Captured(
                store,
                store.read(SOURCE, Source),
                load_config(directory / "n2s.toml"),
                project,
                parameters,
            )
        except (OSError, ConfigError, ServiceError, *READ_ERRORS):
            error = self.projects._unreadable_error()
            raise ServiceError.from_issues(
                409, desktop_issues(error.issues, episode_id, None)
            ) from None

    def edit(
        self, project_id: str, episode_id: str, shot_id: str, values: ShotEditValues
    ) -> EpisodeSnapshot:
        return self._write(project_id, episode_id, shot_id, "edit", values)

    def handle(self, project_id: str, episode_id: str, shot_id: str) -> EpisodeSnapshot:
        return self._write(project_id, episode_id, shot_id, "handle")

    def delete(self, project_id: str, episode_id: str, shot_id: str) -> EpisodeSnapshot:
        return self._write(project_id, episode_id, shot_id, "delete")

    def approve(self, project_id: str, episode_id: str) -> EpisodeSnapshot:
        return self._write(project_id, episode_id, None, "approve")

    def _write(
        self,
        project_id: str,
        episode_id: str,
        shot_id: str | None,
        operation: Literal["edit", "handle", "delete", "approve"],
        values: ShotEditValues | None = None,
    ) -> EpisodeSnapshot:
        validate_route(episode_id, shot_id)
        if project_id != EXAMPLE_ID:
            validate_id(project_id)
        with self.projects.access.write(project_id), self.projects.index.lock:
            record = self.projects.index.record(project_id)
            data = self._capture(record, episode_id)
            with observe_author(
                self.projects.root,
                project_id,
                lambda: review2_comparison(
                    data.store, episode_id, shot_id, "save" if operation == "edit" else operation
                ),
                source=self.observation_source,
            ) as observation:
                doc = None
                try:
                    unavailable = self.snapshots._episode_check(data, episode_id)
                    if unavailable or not data.store.exists(board_key(episode_id)):
                        raise ServiceError(
                            409,
                            "missing_artifact",
                            episode_id,
                            "本集分镜尚未生成，请先生成后再审核。",
                        )
                    doc = load_episode(data.store, board_key(episode_id))
                    # 路径只决定写入位置，不能证明正文或原始副本属于这一集。
                    originals = [doc]
                    if data.store.exists(pristine_key(episode_id)):
                        originals.append(load_episode(data.store, pristine_key(episode_id)))
                    if any(item.episode.episode_id != episode_id for item in originals):
                        raise ServiceError(
                            409,
                            "project_unreadable",
                            episode_id,
                            "本集分镜或原始副本的集编号不一致，请检查作品文件后重试。",
                        )

                    def candidate(value: EpisodeDocument) -> None:
                        nonlocal doc
                        doc = value

                    if operation == "approve":
                        result = confirm_review2(data.store, episode_id, data.source, data.config)
                        issues = result.issues
                    else:
                        args = (data.store, episode_id, shot_id)
                        methods = {
                            "edit": edit_episode_shot,
                            "handle": handle_episode_shot,
                            "delete": delete_episode_shot,
                        }
                        if operation == "edit":
                            args += (values,)
                        issues = methods[operation](
                            *args, data.source, data.config, on_candidate=candidate
                        )
                    if issues:
                        raise ServiceError.from_issues(422, desktop_issues(issues, episode_id, doc))
                    reopen_edited_boards(data.store)
                    refresh_staleness(data.store, data.source, data.config)
                    record.updated_at = datetime.now(UTC).isoformat()
                    data = replace(data, project=summarize(record, data.store))
                    response = self.snapshots.episode_from(data, episode_id)
                except ServiceError as error:
                    raise ServiceError.from_issues(
                        error.status_code, desktop_issues(error.issues, episode_id, doc)
                    ) from None
                except READ_ERRORS:
                    raise ServiceError.from_issues(
                        409,
                        desktop_issues(self.projects._unreadable_error().issues, episode_id, None),
                    ) from None
                index = self.projects.index.read()
                index.projects = [
                    record if p.project_id == project_id else p for p in index.projects
                ]
                changes = data.store.changes()
                changes[self.projects.index.path] = index.model_dump_json(indent=2).encode("utf-8")
                observation.prepare()
                write_bundle(self.projects.root, changes)
                observation.committed()
                try:
                    self.snapshots.publish_locked(project_id)
                except Exception:  # noqa: BLE001 — 提交成功后不能向作者报告保存失败。
                    self.snapshots.remove(project_id)
                if self.snapshots._cache.get(project_id) is None:
                    self.projects._snapshots.pop(project_id, None)
                return response

    def invalid_request(
        self, project_id: str, episode_id: str, shot_id: str, details: list[dict]
    ) -> list[Issue]:
        # 格式失败也只读当前作品；不调用刷新、保存或生成。
        try:
            validate_route(episode_id, shot_id)
        except ServiceError:
            return request_issues(details, episode_id, None, None)
        if project_id != EXAMPLE_ID:
            validate_id(project_id)
        with self.projects.access.write(project_id), self.projects.index.lock:
            record = self.projects.index.record(project_id)
            data = self._capture(record, episode_id)
            try:
                doc = load_episode(data.store, board_key(episode_id))
            except READ_ERRORS:
                doc = None
            return request_issues(details, episode_id, shot_id, doc)
