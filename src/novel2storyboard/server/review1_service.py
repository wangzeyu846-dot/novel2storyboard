"""审核写服务：作品占用内验证暂存内容，提交后才发布完整快照。"""

from dataclasses import replace
from datetime import UTC, datetime

from novel2storyboard.observations.author import AuthorOperation, EmptyOperation, observe_author
from novel2storyboard.observations.author_content import Source as ObservationSource
from novel2storyboard.observations.author_content import approval, review1_comparison
from novel2storyboard.pipeline.config import ConfigError, load_config
from novel2storyboard.pipeline.gates import reopen_edited_boards
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.review import confirm_review1, recheck_review1
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import SOURCE, RunStore
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.draft_edits import DraftValidationError
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import ProjectOverview
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.project_index import validate_id
from novel2storyboard.server.project_summary import summarize
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.read_models import Review1Snapshot
from novel2storyboard.server.review1_changes import apply_review1_change
from novel2storyboard.server.review1_errors import request_target
from novel2storyboard.server.review1_models import Review1Change
from novel2storyboard.server.review1_store import Review1WriteStore
from novel2storyboard.server.review1_targets import review1_issues
from novel2storyboard.server.snapshot_checks import check_artifacts
from novel2storyboard.server.snapshots import READ_ERRORS, Captured, SnapshotService
from novel2storyboard.server.storage import write_bundle


class Review1Service:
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

    def _capture(self, record) -> Captured:
        try:
            project, parameters = self.projects._refresh(record)
            directory = self.projects.index.directory(record)
            store = Review1WriteStore(RunStore(directory))
            check_artifacts(store)
            return Captured(
                store,
                store.read(SOURCE, Source),
                load_config(directory / "n2s.toml"),
                project,
                parameters,
            )
        except (OSError, ConfigError, ServiceError, *READ_ERRORS):
            raise self.projects._unreadable_error() from None

    @staticmethod
    def _loaded(data: Captured):
        loaded, issues, _ = recheck_review1(data.store, data.source, data.config)
        # 解析失败与可以保存的业务问题分开；坏文件不能被一次编辑覆盖。
        expected = len(data.source.chapters) + 3
        if len(loaded) != expected:
            if any(issue.code == "invalid_json" for issue in issues):
                raise ProjectService._unreadable_error()
            raise ServiceError.from_issues(409, review1_issues(issues, loaded))
        return loaded

    def edit(self, project_id: str, change: Review1Change) -> Review1Snapshot:
        if project_id != EXAMPLE_ID:
            validate_id(project_id)
        with self.projects.access.write(project_id), self.projects.index.lock:
            record = self.projects.index.record(project_id)
            data = self._capture(record)
            loaded = self._loaded(data)
            with observe_author(
                self.projects.root,
                project_id,
                lambda: review1_comparison(data.store, change),
                source=self.observation_source,
            ) as operation:
                try:
                    apply_review1_change(data.store, data.source, change)
                except DraftValidationError as error:
                    issues = [
                        ValidationIssue(i.code, f"{error.key}.{i.where}", i.message)
                        for i in error.issues
                    ]
                    raise ServiceError.from_issues(422, review1_issues(issues, loaded)) from None
                except ServiceError as error:
                    for issue in error.issues:
                        issue.target = request_target(
                            change.model_dump(), ambiguous=issue.code == "review1_target_ambiguous"
                        )
                    raise
                result = self.snapshots.review1_from(data)
                self._commit(record, data, operation)
                return result

    def approve(self, project_id: str) -> ProjectOverview:
        if project_id != EXAMPLE_ID:
            validate_id(project_id)
        with self.projects.access.write(project_id), self.projects.index.lock:
            record = self.projects.index.record(project_id)
            data = self._capture(record)
            loaded = self._loaded(data)
            with observe_author(
                self.projects.root,
                project_id,
                lambda: approval("review1", "review1"),
                source=self.observation_source,
            ) as operation:
                result = confirm_review1(data.store, data.source, data.config)
                if not result.ok:
                    raise ServiceError.from_issues(422, review1_issues(result.issues, loaded))
                reopen_edited_boards(data.store)
                refresh_staleness(data.store, data.source, data.config)
                record.updated_at = datetime.now(UTC).isoformat()
                data = replace(data, project=summarize(record, data.store))
                response = self.snapshots.overview_from(data)
                self._commit(record, data, operation, update_time=False)
                return response

    def _commit(
        self,
        record,
        data: Captured,
        operation: AuthorOperation | EmptyOperation,
        *,
        update_time: bool = True,
    ) -> None:
        if update_time:
            record.updated_at = datetime.now(UTC).isoformat()
        index = self.projects.index.read()
        index.projects = [
            record if p.project_id == record.project_id else p for p in index.projects
        ]
        changes = data.store.changes()
        changes[self.projects.index.path] = index.model_dump_json(indent=2).encode("utf-8")
        operation.prepare()
        write_bundle(self.projects.root, changes)
        operation.committed()
        try:
            self.snapshots.publish_locked(record.project_id)
        except Exception:  # noqa: BLE001 — 提交已成功，响应必须保持成功；下次读取重建缓存。
            self.snapshots.remove(record.project_id)
            self.projects._snapshots.pop(record.project_id, None)
