"""存储目录的独占锁：同一个目录同一时间只让一个进程写。

两个进程开同一个目录时，各自内存里有一份白板，后存的会盖掉先存的。锁用 ``flock`` 加在
``<root>/.lock`` 上：

* 进程退出、崩溃或者被杀，系统自动放开，不会留下要手动清理的锁；
* 锁文件本身留在目录里，只写着占用者的进程号和电脑名，给提示和日志用；
* 同一个进程重复打开同一个目录不算冲突，共用一把锁，最后一个关掉时放开；
* 目录只读、磁盘不支持锁（有些网络盘）时照常打开，只在日志里记一行。
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Deque, Dict, Iterator, Optional

try:
    import fcntl
except ImportError:  # 忽略：Windows 没有 flock，下面按「不支持锁」处理并记日志
    fcntl = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

LOCK_NAME = ".lock"
# 等前一个进程退出的时间：更新重启时旧进程可能还在保存
LOCK_WAIT = 5.0
RETRY = 0.1


class StorageBusyError(RuntimeError):
    """存储目录正由另一个进程使用。说明是给用户看的，一行一句（docs/ui-text.md）。

    ``holder`` 是占用者写下的信息（``pid``、``host``、``since``），读不到时是空字典。"""

    def __init__(self, root: Path, holder: Dict[str, Any]):
        self.root = root
        self.holder = holder
        super().__init__("这些白板正在别处打开\n先退出另一个窗口或另一台电脑上的白板再重新打开")


class _Held:
    def __init__(self, fd: int):
        self.fd = fd
        self.count = 1


_guard = threading.Lock()
_held: Dict[str, _Held] = {}
# 垃圾回收时要放开的锁。回收可能就发生在拿着 _guard 的线程里，不能在那时等 _guard
_dropped: "Deque[DirLock]" = deque()


@contextmanager
def _exclusive() -> Iterator[None]:
    with _guard:
        yield
    _release_dropped()


def _release_dropped() -> None:
    """放开排着队的锁。别的线程（或者被回收打断的自己）拿着 _guard 时不等，由它做完之后来放。"""
    while _dropped and _guard.acquire(blocking=False):
        try:
            while _dropped:
                _dropped.popleft()._release()
        finally:
            _guard.release()


class DirLock:
    """``acquire`` 拿到的一把锁。``release`` 可以重复调用；``locked`` 为 False 表示没能加锁、照常打开。"""

    def __init__(self, key: Optional[str]):
        self._key = key

    @property
    def locked(self) -> bool:
        return self._key is not None

    def release(self) -> None:
        with _exclusive():
            self._release()

    def drop(self) -> None:
        """给垃圾回收的收尾用：不等待，马上或者稍后放开。"""
        _dropped.append(self)
        _release_dropped()

    def _release(self) -> None:
        key, self._key = self._key, None
        held = _held.get(key) if key is not None else None
        if held is None:
            return
        held.count -= 1
        if held.count == 0:
            del _held[key]
            os.close(held.fd)  # 关掉文件就放开了锁


def acquire(root: Path, wait: float = LOCK_WAIT) -> DirLock:
    """锁住 ``root``。别的进程占着时最多等 ``wait`` 秒，仍然占着就抛 :class:`StorageBusyError`。"""
    key = os.path.realpath(root)
    path = Path(root) / LOCK_NAME
    deadline = time.monotonic() + wait
    while True:
        with _exclusive():
            held = _held.get(key)
            if held is not None:
                held.count += 1
                return DirLock(key)
            fd = _try_lock(path)
            if fd is not None:
                if fd < 0:
                    return DirLock(None)
                _held[key] = _Held(fd)
                return DirLock(key)
        if time.monotonic() >= deadline:
            break
        time.sleep(RETRY)
    holder = _read_holder(path)
    if _is_gone(holder):
        # 占用者已经不在，锁却没放开：被它留下的子进程继承着。不能为此把用户挡在外面
        log.warning("dirlock.acquire：占用 %s 的进程 %s 已经退出，不加锁打开", root, holder.get("pid"))
        return DirLock(None)
    log.error("dirlock.acquire：%s 正由另一个进程使用：%s", root, holder or "占用者未知")
    raise StorageBusyError(Path(root), holder)


def _try_lock(path: Path) -> Optional[int]:
    """锁上了返回文件描述符；别的进程占着返回 None；这个目录加不了锁返回 -1。"""
    if fcntl is None:
        log.warning("dirlock._try_lock：这个系统没有 flock，%s 不加锁打开", path.parent)
        return -1
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0), 0o644)
    except OSError as exc:
        log.warning("dirlock._try_lock：%s 建不了锁文件（目录可能只读），不加锁打开：%s", path.parent, exc)
        return -1
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):  # 忽略：别的进程占着，由 acquire 等待并报告
        os.close(fd)
        return None
    except OSError as exc:
        log.warning("dirlock._try_lock：%s 所在的磁盘不支持锁，不加锁打开：%s", path.parent, exc)
        os.close(fd)
        return -1
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "since": time.time()}).encode(), 0)
    except OSError as exc:
        log.warning("dirlock._try_lock：%s 写不进占用者信息（锁仍然有效）：%s", path, exc)
    return fd


def _read_holder(path: Path) -> Dict[str, Any]:
    try:
        holder = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("dirlock._read_holder：%s 读不出占用者：%s", path, exc)
        return {}
    return holder if isinstance(holder, dict) else {}


def _is_gone(holder: Dict[str, Any]) -> bool:
    """占用者写着是本机的进程，而这个进程已经没有了。拿不准时当作还在。"""
    pid = holder.get("pid")
    if holder.get("host") != socket.gethostname() or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:  # 忽略：这就是要找的答案，由 acquire 记日志
        return True
    except OSError as exc:
        log.debug("dirlock._is_gone：查不了进程 %s，当作还在：%s", pid, exc)
    return False
