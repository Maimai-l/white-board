"""写文件用的临时文件：先在目标旁边写好再换过去，中途被杀留下的下次打开时清掉。

临时文件的名字里有写它的电脑和进程：``.tmp-<电脑>-<进程号>-<随机>``。清理时只删确定没人在写的：
本机上那个进程已经不在了，或者就是自己、而自己没有在写。认不出是谁写的（旧版本写的、同步盘上别的
电脑写的）看不出还在不在写，放了一天的才删。
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Set

log = logging.getLogger(__name__)

PREFIX = ".tmp-"
# 认不出是谁写的，放了这么久才当成没人要的（秒）
ABANDONED = 24 * 3600

_guard = threading.Lock()  # 建临时文件和登记之间不能插进一次清理
_writing: Set[str] = set()


def _host() -> str:
    return hashlib.blake2b(socket.gethostname().encode("utf-8"), digest_size=4).hexdigest()


@contextmanager
def beside(path: Path) -> Iterator[str]:
    """``path`` 旁边的一个空临时文件。在 ``with`` 里写好、换过去；没换过去的在结束时删掉。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _guard:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f"{PREFIX}{_host()}-{os.getpid()}-")
        os.close(fd)
        _writing.add(os.path.basename(tmp))
    try:
        yield tmp
    finally:
        try:
            Path(tmp).unlink(missing_ok=True)
        finally:
            _writing.discard(os.path.basename(tmp))


def clear(folder: Path) -> None:
    """删掉 ``folder`` 里没人在写的临时文件。删不掉只记日志，不影响打开。"""
    removed = 0
    for path in folder.glob(f"{PREFIX}*"):
        try:
            with _guard:
                if _in_use(path):
                    continue
                path.unlink(missing_ok=True)
            removed += 1
        except OSError as exc:
            log.warning("tempfiles.clear：没写完的临时文件 %s 删不掉：%s", path, exc)
    if removed:
        log.warning("tempfiles.clear：%s 里清掉 %d 个没写完的临时文件（上次写到一半时进程没了）", folder, removed)


def _in_use(path: Path) -> bool:
    owner = path.name[len(PREFIX) :].split("-")
    if len(owner) == 3 and owner[0] == _host() and owner[1].isdigit():
        pid = int(owner[1])
        if pid == os.getpid():
            return path.name in _writing
        if not is_running(pid):
            return False
    return time.time() - path.stat().st_mtime < ABANDONED


def is_running(pid: int) -> bool:
    """本机上有没有这个进程。拿不准时当作有。"""
    if os.name == "nt":  # Windows 上 os.kill 会真的结束那个进程
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:  # 忽略：这就是要找的答案
        return False
    except (OSError, OverflowError) as exc:
        log.debug("tempfiles.is_running：查不了进程 %s，当作还在：%s", pid, exc)
    return True
