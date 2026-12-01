"""捕获输入时不跟随符号链接；只读取固定输入，不访问调用记录。"""

import errno
import hashlib
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from novel2storyboard.server import export_limits
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.snapshot_store import ARTIFACT_KEY

REQUIRED = {"state.json", "source.json", "settings.json", "project.json", "n2s.toml"}


def changed() -> ServiceError:
    return ServiceError(
        409, "export_changed", "projectId", "作品内容已变化，请刷新导出预览后重试。"
    )


def read_file(root: Path, name: str) -> bytes:
    """逐级目录句柄防止检查后被换成链接；不读取非普通文件。"""
    parts = Path(name).parts
    if not root.is_absolute() or not parts or Path(name).is_absolute() or ".." in parts:
        raise ValueError("捕获路径必须为内部相对路径。")
    descriptors = []
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
        # O_NOFOLLOW 只保护最后一个分量，所以绝对根到文件父目录也要逐级打开。
        parent = os.open(root.anchor, flags)
        descriptors.append(parent)
        for part in (*root.parts[1:], *parts[:-1]):
            parent = os.open(part, flags, dir_fd=parent)
            descriptors.append(parent)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        descriptors.append(fd)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("导出输入必须是普通文件。")
        export_limits.check_export_size(before.st_size)
        chunks = []
        total = 0
        # 多读至多一个字节即可判断超限，文件边读边增长也不能无限占用内存。
        while chunk := os.read(fd, min(1024 * 1024, export_limits.MAX_EXPORT_BYTES - total + 1)):
            total += len(chunk)
            export_limits.check_export_size(total)
            chunks.append(chunk)
        after = os.fstat(fd)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise changed()
        return b"".join(chunks)
    except OSError as error:
        if error.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise ServiceError(
                409, "invalid_storage", "projectId", "作品输入包含不支持的链接或目录。"
            ) from None
        raise
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def input_names(directory: Path) -> set[str]:
    names = set(REQUIRED)
    for folder in ("n1", "n2", "n3", "review1", "n4", "n5"):
        for path in (directory / folder).glob("*.json"):
            name = path.relative_to(directory).as_posix()
            if ARTIFACT_KEY.fullmatch(name.removesuffix(".json")):
                names.add(name)
    return names


def read_inputs(directory: Path) -> dict[str, bytes]:
    payload = {}
    total = 0
    for name in sorted(input_names(directory)):
        content = read_file(directory, name)
        total += len(content)
        export_limits.check_export_size(total)
        payload[name] = content
    return payload


def fingerprint_files(payload: Mapping[str, bytes]) -> str:
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(payload.items())}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
