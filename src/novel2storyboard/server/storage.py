"""项目配置与审核产物的可恢复写入；不接受页面提供的路径。"""

import json
import re
import shutil
import tempfile
from pathlib import Path

from novel2storyboard.pipeline.config_io import atomic_write
from novel2storyboard.server.errors import ServiceError

REVIEW1_FILE = re.compile(
    r"(?:n1/ch[0-9]+|n2/bible_draft|n3/plan_draft|review1/(?:bible|points|plan))\.json"
)
REVIEW2_FILE = re.compile(r"n5/E[0-9]{2,}\.json")


def checked_path(root: Path, relative: str) -> Path:
    """应用内部路径也检查目录及文件符号链接，避免损坏索引越出数据根。"""
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or ".." in parts:
        raise ServiceError(
            500, "invalid_storage", "projectId", "作品目录记录无效，请检查应用数据。"
        )
    current = root
    for part in parts:
        current /= part
        if current.is_symlink():
            raise ServiceError(
                500, "invalid_storage", "projectId", "作品目录包含不支持的符号链接。"
            )
    return current


def _target(root: Path, relative: str) -> Path:
    parts = Path(relative).parts
    allowed = relative == "projects.json" or (
        len(parts) >= 3
        and parts[0] == "projects"
        and (
            (
                len(parts) == 3
                and parts[2] in {"n2s.toml", "settings.json", "state.json", "project.json"}
            )
            or (
                len(parts) == 4
                and (
                    REVIEW1_FILE.fullmatch("/".join(parts[2:]))
                    or REVIEW2_FILE.fullmatch("/".join(parts[2:]))
                )
            )
        )
    )
    if not allowed:
        raise ServiceError(500, "invalid_storage", "projectId", "作品配置恢复记录无效。")
    return checked_path(root, relative)


def _pending_restore(root: Path, journal: Path, manifest: Path) -> list[tuple[Path, bytes | None]]:
    try:
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            raise TypeError
        pending: dict[Path, bytes | None] = {}
        for i, entry in enumerate(entries):
            if (
                not isinstance(entry, dict)
                or set(entry) != {"path", "existed"}
                or not isinstance(entry["path"], str)
                or not isinstance(entry["existed"], bool)
            ):
                raise ValueError
            path = _target(root, entry["path"])
            if path in pending:
                raise ValueError
            backup = checked_path(journal, f"{i}.old")
            # 先读齐所有必要备份；缺失后续备份时，不能先把第一份文件恢复了。
            pending[path] = backup.read_bytes() if entry["existed"] else None
        return list(pending.items())
    except (ValueError, TypeError):
        raise ServiceError(500, "invalid_storage", "projectId", "作品恢复记录无效。") from None


def _discard_journal(journal: Path, *, committed: bool) -> None:
    # 先让已处理日志退出恢复流程，再递归删除；清理中断不能撤销已确定的结果。
    try:
        (journal / "manifest.json").unlink(missing_ok=True)
    except OSError:
        if committed:
            return  # 提交标志仍在，下次只重试清理，不能把成功误报成失败。
        raise  # 回滚清单还在时必须阻止继续写入，避免旧日志以后回放覆盖新结果。
    try:
        shutil.rmtree(journal)
    except OSError:
        pass  # 清单已移除，剩余文件由下次启动清理，不再参与回滚。


def _restore(root: Path, journal: Path) -> None:
    manifest = checked_path(journal, "manifest.json")
    committed = checked_path(journal, "committed")
    if any(p.exists() and not p.is_file() for p in (manifest, committed)):
        raise ServiceError(500, "invalid_storage", "projectId", "作品恢复记录无效。")
    is_committed = committed.exists()
    if manifest.is_file() and not is_committed:
        for path, data in _pending_restore(root, journal, manifest):
            if data is not None:
                atomic_write(path, data)
            else:
                path.unlink(missing_ok=True)
    _discard_journal(journal, committed=is_committed)


def recover_changes(root: Path) -> None:
    for journal in root.glob(".change-*"):
        if journal.is_symlink() or not journal.is_dir():
            raise ServiceError(500, "invalid_storage", "projectId", "作品配置恢复目录无效。")
        _restore(root, journal)


def write_bundle(root: Path, changes: dict[Path, bytes]) -> None:
    """失败恢复全部旧值；进程中断留下的日志由下次启动恢复。调用方持有索引和作品锁。"""
    journal = Path(tempfile.mkdtemp(prefix=".change-", dir=root))
    entries = []
    try:
        for i, (path, data) in enumerate(changes.items()):
            relative = path.relative_to(root).as_posix()
            _target(root, relative)
            existed = path.exists()
            if existed:
                (journal / f"{i}.old").write_bytes(path.read_bytes())
            (journal / f"{i}.new").write_bytes(data)
            entries.append({"path": relative, "existed": existed})
        atomic_write(journal / "manifest.json", json.dumps(entries).encode("utf-8"))
        for i, entry in enumerate(entries):
            atomic_write(_target(root, entry["path"]), (journal / f"{i}.new").read_bytes())
        atomic_write(journal / "committed", b"1")
    except BaseException:
        _restore(root, journal)
        raise
    _discard_journal(journal, committed=True)
