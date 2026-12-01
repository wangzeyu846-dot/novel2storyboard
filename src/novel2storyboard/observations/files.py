"""锚定目录描述符，拒绝链接；同目录刷盘后以不覆盖方式原子发布。"""

import ctypes
import errno
import os
import re
import stat
import sys
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from .types import UUID_PATTERN

MAX_EVENT_BYTES = 64 * 1024
MAX_EVENTS = 10_000
MAX_TOTAL_BYTES = 64 * 1024 * 1024
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def valid_identifier(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(UUID_PATTERN, value) is not None


@contextmanager
def event_directory(root: Path, project_id: str, *, create: bool = False):
    if not valid_identifier(project_id):
        raise ValueError("非法作品标识")
    path = Path(root)
    if not path.is_absolute() or ".." in path.parts or len(path.parts) > 64:
        raise ValueError("非法观察根目录")
    parts = (*path.parts[1:], "observations", "v1", "projects", project_id, "events")
    parent = os.open(path.anchor, DIRECTORY_FLAGS)
    try:
        for part in parts:
            try:
                child = os.open(part, DIRECTORY_FLAGS, dir_fd=parent)
            except FileNotFoundError:
                if not create:
                    raise
                with suppress(FileExistsError):
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                child = os.open(part, DIRECTORY_FLAGS, dir_fd=parent)
            os.close(parent)
            parent = child
        yield parent
    finally:
        with suppress(OSError):
            os.close(parent)


def fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_nlink,
        info.st_mode,
    )


def read_file(parent: int, name: str) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise OSError(errno.EINVAL, "观察文件类型不可用")
        if not 0 < before.st_size <= MAX_EVENT_BYTES:
            raise OSError(errno.EFBIG, "观察文件超限")
        data = bytearray()
        while len(data) <= before.st_size:
            chunk = os.read(fd, before.st_size + 1 - len(data))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != before.st_size or fingerprint(before) != fingerprint(os.fstat(fd)):
            raise OSError(errno.EBUSY, "观察文件读取期间变化")
        return bytes(data)
    finally:
        with suppress(OSError):
            os.close(fd)


def rename_exclusive(parent: int, temporary: str, target: str) -> None:
    # Python 的 rename/replace 会覆盖目标；必须使用系统的排他改名原语。
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        operation, flags = getattr(libc, "renameatx_np", None), 0x00000004
    elif sys.platform == "linux":
        operation, flags = getattr(libc, "renameat2", None), 1
    else:
        operation, flags = None, 0
    if operation is None:
        raise OSError(errno.ENOTSUP, "平台不支持排他发布")
    operation.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    operation.restype = ctypes.c_int
    if operation(parent, temporary.encode(), parent, target.encode(), flags) != 0:
        raise OSError(ctypes.get_errno(), "观察事件发布失败")


def publish(parent: int, name: str, content: bytes) -> None:
    if not 0 < len(content) <= MAX_EVENT_BYTES:
        raise ValueError("观察事件超限")
    temporary = ".pending-" + str(uuid4())
    fd = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
    )
    try:
        offset = 0
        while offset < len(content):
            written = os.write(fd, content[offset:])
            if written <= 0:
                raise OSError(errno.EIO, "观察文件未写入")
            offset += written
        os.fsync(fd)
        rename_exclusive(parent, temporary, name)
        os.fsync(parent)
    finally:
        with suppress(OSError):
            os.close(fd)
        # 只清理本次拥有的临时文件；遗留半写文件由读端标为部分记录。
        with suppress(OSError):
            os.unlink(temporary, dir_fd=parent)
