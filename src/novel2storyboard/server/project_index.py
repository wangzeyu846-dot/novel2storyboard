"""作品索引仅记录应用内 UUID 目录，标题永远不参与路径拼接。"""

from pathlib import Path
from threading import RLock
from typing import Literal
from uuid import UUID

from pydantic import Field, ValidationError

from novel2storyboard.pipeline.config_io import atomic_write
from novel2storyboard.schema.common import StrictModel
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.storage import checked_path, recover_changes


def validate_id(project_id: str) -> None:
    try:
        if str(UUID(project_id)) == project_id:
            return
    except (ValueError, AttributeError):
        pass
    raise ServiceError(404, "project_not_found", "projectId", "未找到这部作品。")


class ProjectRecord(StrictModel):
    project_id: str
    name: str
    run_dir: str
    updated_at: str


class ProjectIndex(StrictModel):
    format_version: Literal[1] = 1
    projects: list[ProjectRecord] = Field(default_factory=list)


class IndexStore:
    def __init__(self, root: Path):
        self.root = root
        self.lock = RLock()

    @property
    def path(self) -> Path:
        return checked_path(self.root, "projects.json")

    def ensure_no_recovery(self) -> None:
        if any(self.root.glob(".change-*")):
            raise ServiceError(
                409,
                "export_recovery_required",
                "projectId",
                "作品有待恢复的保存记录，请重新打开应用完成恢复后再导出。",
            )

    def read(self, *, read_only: bool = False) -> ProjectIndex:
        # 也覆盖本次进程里回滚暂时失败的情况；恢复成功前不得读取混合版本。
        if read_only:
            self.ensure_no_recovery()
        else:
            recover_changes(self.root)
        if not self.path.exists():
            return ProjectIndex()
        try:
            if read_only:
                from novel2storyboard.server.export_files import read_file

                payload = read_file(self.root, "projects.json")
            else:
                payload = self.path.read_bytes()
            index = ProjectIndex.model_validate_json(payload)
            ids = set()
            for record in index.projects:
                validate_id(record.project_id)
                if record.project_id in ids or record.run_dir != f"projects/{record.project_id}":
                    raise ValueError("无效目录或重复作品")
                ids.add(record.project_id)
            return index
        except (ValueError, ValidationError, ServiceError):
            raise ServiceError(
                500, "invalid_index", "projects", "作品索引损坏，原文件已保留，请检查应用数据。"
            ) from None

    def save(self, index: ProjectIndex) -> None:
        atomic_write(self.path, index.model_dump_json(indent=2).encode("utf-8"))

    def record(self, project_id: str, *, read_only: bool = False) -> ProjectRecord:
        validate_id(project_id)
        with self.lock:
            for record in self.read(read_only=read_only).projects:
                if record.project_id == project_id:
                    return record
        raise ServiceError(404, "project_not_found", "projectId", "未找到这部作品。")

    def directory(self, record: ProjectRecord) -> Path:
        directory = checked_path(self.root, record.run_dir)
        if not directory.is_dir():
            raise ServiceError(
                500, "missing_project", "projectId", "作品目录不可用，原索引已保留。"
            )
        # RunStore 依照内部键访问嵌套文件，提前拒绝目录内的符号链接。
        if any(path.is_symlink() for path in directory.rglob("*")):
            raise ServiceError(
                500, "invalid_storage", "projectId", "作品目录包含不支持的符号链接。"
            )
        return directory
