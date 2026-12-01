"""控制管道关闭时停止服务，主进程异常退出也不会留下孤立后端。"""

import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager


@contextmanager
def parent_pipe_guard(request_exit: Callable[[], None], fd: int) -> Iterator[None]:
    finished = threading.Event()

    def watch() -> None:
        try:
            # 不读取 sys.stdin 的缓冲对象，避免守护线程阻碍解释器退出。
            while os.read(fd, 1024):
                pass
        except OSError:
            # 控制管道不可读也表示父进程已无法继续管理本次服务。
            pass
        if finished.is_set():
            return
        request_exit()
        # 父进程已消失时无法替我们强制清理，给正常收尾留出有限时间。
        if not finished.wait(5):
            os._exit(0)

    threading.Thread(target=watch, name="jingshu-parent-pipe", daemon=True).start()
    try:
        yield
    finally:
        finished.set()
