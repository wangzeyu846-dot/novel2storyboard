"""有界读取固定报告；逐级句柄拒绝文件及父目录链接，不创建任何文件。"""

import os
import stat
from pathlib import Path

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.report_parser import REPORT_BYTES, oversized_report


def unavailable_report() -> ServiceError:
    return ServiceError(404, "report_unavailable", "report", "评测报告资源不可用，请检查安装资源。")


def read_report(path: Path | None) -> bytes:
    if path is None or not path.is_absolute() or ".." in path.parts:
        raise unavailable_report()
    descriptors = []
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        parent = os.open(path.anchor, flags)
        descriptors.append(parent)
        for part in path.parts[1:-1]:
            parent = os.open(part, flags, dir_fd=parent)
            descriptors.append(parent)
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        descriptors.append(fd)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise unavailable_report()
        if before.st_size > REPORT_BYTES:
            raise oversized_report()
        content = bytearray()
        while chunk := os.read(fd, min(65_536, REPORT_BYTES + 1 - len(content))):
            content.extend(chunk)
            if len(content) > REPORT_BYTES:
                raise oversized_report()
        after = os.fstat(fd)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ) or len(content) != after.st_size:
            raise unavailable_report()
        return bytes(content)
    except (OSError, ValueError):
        raise unavailable_report() from None
    finally:
        for fd in reversed(descriptors):
            os.close(fd)
