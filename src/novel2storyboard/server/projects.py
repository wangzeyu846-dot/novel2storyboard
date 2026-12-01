"""作品索引、预览与参数的服务入口；不导入 CLI，不创建模型客户端。"""

import os
import shutil
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from novel2storyboard.pipeline.config import ConfigError
from novel2storyboard.pipeline.config_io import atomic_write, save_config
from novel2storyboard.pipeline.project import initialize_project
from novel2storyboard.pipeline.store import ArtifactError, RunStore
from novel2storyboard.schema import ProjectSettings
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.imports import PreviewCache
from novel2storyboard.server.models import (
    AdaptationParameters,
    ImportPreview,
    ProjectSummary,
    RemovalResult,
)
from novel2storyboard.server.project_access import EXAMPLE_ID, ProjectAccess
from novel2storyboard.server.project_config import (
    ProjectMetadata,
    initialize_defaults,
    merge_parameters,
    parameter_changes,
    read_parameters,
)
from novel2storyboard.server.project_index import IndexStore, ProjectRecord, validate_id
from novel2storyboard.server.project_summary import summarize, unreadable_summary
from novel2storyboard.server.storage import checked_path, recover_changes, write_bundle


class ProjectService:
    def __init__(self, root: Path, default_config_path: Path, *, example=None):
        self.example = example
        self.on_change: Callable[[str], None] = lambda project_id: None
        self.on_remove: Callable[[str], None] = lambda project_id: None
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        recover_changes(self.root)
        self._defaults = initialize_defaults(self.root, default_config_path)
        self.index = IndexStore(self.root)
        self.access = ProjectAccess()
        self.imports = PreviewCache()
        self._snapshots: dict[str, tuple[ProjectSummary, AdaptationParameters] | None] = {}
        # 后续运行占用开始前已有完整快照，繁忙时无需读取正在变化的文件。
        for record in self.index.read().projects:
            self._shelf_summary(record)

    def defaults(self) -> AdaptationParameters:
        return AdaptationParameters(
            duration_sec=self._defaults.targets.duration_sec,
            shots=self._defaults.targets.shots,
            max_cost_per_run=self._defaults.max_cost_per_run,
        )

    def preview(self, text: str | bytes, display_name: str | None = None) -> ImportPreview:
        return self.imports.preview(text, display_name)

    def _refresh(self, record: ProjectRecord) -> tuple[ProjectSummary, AdaptationParameters]:
        try:
            directory = self.index.directory(record)
            metadata = ProjectMetadata.model_validate_json(
                (directory / "project.json").read_bytes()
            )
            if metadata.project_id != record.project_id or metadata.name != record.name:
                raise ValueError("作品信息与索引不一致")
            # 桌面创建时必定有状态文件，不能沿用核心缺失时视为新目录的宽松行为。
            if not (directory / "state.json").is_file():
                raise ValueError("作品状态文件缺失")
            snapshot = (summarize(record, RunStore(directory)), read_parameters(directory))
        except (
            OSError,
            ArtifactError,
            ConfigError,
            ValueError,
            TypeError,
            AttributeError,
            RecursionError,
            ServiceError,
        ):
            # 仅隔离这部作品的文件读取；不掩盖索引、默认配置或恢复记录的全局错误。
            # 清掉旧快照，避免繁忙时又把已知坏数据展示为正常。
            self._snapshots[record.project_id] = None
            raise self._unreadable_error() from None
        self._snapshots[record.project_id] = snapshot
        return snapshot

    @staticmethod
    def _unreadable_error() -> ServiceError:
        return ServiceError(
            409,
            "project_unreadable",
            "projectId",
            "作品数据无法读取，请检查作品数据是否完整。文件仍保留在应用数据目录。",
        )

    def _snapshot(self, project_id: str) -> tuple[ProjectSummary, AdaptationParameters]:
        record = self.index.record(project_id)
        with self.access.read(project_id) as readable:
            snapshot = self._refresh(record) if readable else self._snapshots.get(project_id)
            if snapshot is None:
                if project_id in self._snapshots:
                    raise self._unreadable_error()
                raise ServiceError(409, "project_busy", "projectId", "作品正在处理中，请稍后重试。")
            return tuple(item.model_copy(deep=True) for item in snapshot)

    def _shelf_summary(self, record: ProjectRecord) -> ProjectSummary:
        try:
            return self._snapshot(record.project_id)[0]
        except ServiceError as error:
            if error.issues[0].code != "project_unreadable":
                raise
            return unreadable_summary(record)

    def list(self) -> list[ProjectSummary]:
        with self.index.lock:
            records = self.index.read().projects
            # 轮询书架时移除作品也必须等这次完整读取结束，不能读到半份索引。
            # 作品读占用是非阻塞的；写方在等索引锁时，此处返回已有完整快照。
            return ([self.example.summary] if self.example is not None else []) + [
                self._shelf_summary(record)
                for record in sorted(records, key=lambda record: record.updated_at, reverse=True)
            ]

    def create(
        self, name: str, preview_id: str, parameters: AdaptationParameters
    ) -> ProjectSummary:
        name = name.strip()
        if not name or len(name) > 200:
            raise ServiceError(422, "invalid_parameter", "name", "作品名称应为 1～200 个字符。")
        parameters = AdaptationParameters.model_validate(parameters.model_dump())
        entry = self.imports.get(preview_id)
        project_id = str(uuid4())
        record = ProjectRecord(
            project_id=project_id,
            name=name,
            run_dir=f"projects/{project_id}",
            updated_at=datetime.now(UTC).isoformat(),
        )
        with self.index.lock:
            index = self.index.read()
            parent = checked_path(self.root, "projects")
            parent.mkdir(exist_ok=True, mode=0o700)
            staged = Path(tempfile.mkdtemp(prefix=".new-", dir=parent))
            final = checked_path(self.root, record.run_dir)
            published = False
            try:
                initialize_project(
                    RunStore(staged),
                    entry.source,
                    ProjectSettings(aspect_ratio=parameters.aspect_ratio),
                )
                save_config(staged / "n2s.toml", merge_parameters(self._defaults, parameters))
                metadata = ProjectMetadata(
                    project_id=project_id, name=name, style_note=parameters.style_note
                )
                atomic_write(
                    staged / "project.json", metadata.model_dump_json(indent=2).encode("utf-8")
                )
                # 完整数据先可读，再发布目录和索引；任何失败不展示半成品。
                summary = summarize(record, RunStore(staged))
                read_parameters(staged)
                os.replace(staged, final)
                published = True
                index.projects.append(record)
                self.index.save(index)
            except BaseException:
                shutil.rmtree(final if published else staged)
                raise
            self._snapshots[project_id] = (summary, parameters.model_copy(deep=True))
            self.on_change(project_id)
            return summary.model_copy(deep=True)

    def parameters(self, project_id: str) -> AdaptationParameters:
        if project_id == EXAMPLE_ID and self.example is not None:
            return self.example.parameters
        return self._snapshot(project_id)[1]

    def update_parameters(
        self, project_id: str, parameters: AdaptationParameters
    ) -> AdaptationParameters:
        if project_id != EXAMPLE_ID:
            validate_id(project_id)
        with self.access.write(project_id), self.index.lock:
            record = self.index.record(project_id)
            self._refresh(record)
            directory = self.index.directory(record)
            changes = parameter_changes(directory, parameters)
            index = self.index.read()
            record.updated_at = datetime.now(UTC).isoformat()
            index.projects = [
                record if item.project_id == project_id else item for item in index.projects
            ]
            changes[self.index.path] = index.model_dump_json(indent=2).encode("utf-8")
            write_bundle(self.root, changes)
            self.on_change(project_id)
            return self._refresh(record)[1].model_copy(deep=True)

    def remove(self, project_id: str) -> RemovalResult:
        if project_id != EXAMPLE_ID:
            validate_id(project_id)
        with self.access.write(project_id), self.index.lock:
            index = self.index.read()
            remaining = [record for record in index.projects if record.project_id != project_id]
            removed = len(remaining) != len(index.projects)
            if removed:
                index.projects = remaining
                self.index.save(index)
                self._snapshots.pop(project_id, None)
                self.on_remove(project_id)
            return RemovalResult(removed=removed)
