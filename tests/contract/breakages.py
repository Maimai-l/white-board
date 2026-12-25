"""故意改坏的地方：证明契约测试和故障测试抓得住（tests/fault/test_breakages.py）。

每一种在运行时换掉现在实现里的一小块。环境变量 ``WB_BREAK`` 写名字就放进去，平时什么都不做::

    WB_BREAK=twice python -m pytest tests/contract tests/fault

换实现时另写一份针对新实现的。
"""

from __future__ import annotations

import itertools
import os
from pathlib import Path
from types import SimpleNamespace

from inksync import hub, storage

Runtime, Hub = hub.BoardRuntime, hub.Hub


def twice():
    """重发的操作又做一遍：已经有的笔画再画一份。"""
    real, count = Runtime.apply, itertools.count()

    def apply(self, raw, *args, **kwargs):
        if isinstance(raw, dict) and raw.get("op") == "add":
            again = [
                {**one, "id": f"{one['id']}-{next(count)}"} if one.get("id") in self.strokes else one
                for one in raw.get("strokes") or []
            ]
            raw = {**raw, "strokes": again}
        return real(self, raw, *args, **kwargs)

    Runtime.apply = apply
    # 服务端自己认得做过的 cid 之后，还要让它认不出来，否则重发的到不了上面这里
    if hasattr(Hub, "_remember"):
        Hub._remember = lambda *_args: None


def half():
    """一条操作只做前一半，照样回执。"""
    real = Runtime.apply

    def apply(self, raw, *args, **kwargs):
        if isinstance(raw, dict):
            for key in ("strokes", "ids"):
                if isinstance(raw.get(key), list) and len(raw[key]) > 1:
                    raw = {**raw, key: raw[key][: len(raw[key]) // 2]}
        return real(self, raw, *args, **kwargs)

    Runtime.apply = apply


def unsaved():
    """回执了，也说存好了，其实没写盘。"""

    def save_all(self):
        for board, runtime in self._runtimes.items():
            if runtime.dirty:
                runtime.saved_version = runtime.version
                self._emit("saved", board, dict(runtime.meta))

    Hub.save_all = Hub.tick = save_all
    Hub._save_soon = lambda self, board, runtime: None


def failed_is_saved():
    """磁盘满了没写下去，照样当成存好了。"""
    real = Hub.save_all

    def save_all(self):
        real(self)
        for runtime in self._runtimes.values():
            runtime.saved_version = runtime.version

    Hub.save_all = save_all


def saved_too_much():
    """写盘期间又来的改动，跟着一起算成存好了。"""
    real = Hub._save_done

    def _save_done(self, board, runtime, _version, future):
        real(self, board, runtime, runtime.version, future)

    Hub._save_done = _save_done


def torn():
    """直接往原来的文件里写，不经过临时文件。"""

    def write(path, data):
        with open(path, "wb") as handle:
            for part in (data[: len(data) // 2], data[len(data) // 2 :]):
                handle.write(part)
                handle.flush()
                os.fsync(handle.fileno())

    def replace(src, dst):
        write(dst, Path(src).read_bytes())
        os.unlink(src)

    storage.atomic_write = write
    storage.os = SimpleNamespace(**{**vars(os), "replace": replace})


def unheard():
    """别人的改动，每三条漏掉一条不广播。"""
    real, count = Hub.send, itertools.count(1)

    async def send(self, conn, message):
        if message["t"] == "op" and next(count) % 3 == 0:
            return
        await real(self, conn, message)

    Hub.send = send


def short():
    """补发时少给一个操作。"""
    real = Runtime.ops_since

    def ops_since(self, since):
        ops = real(self, since)
        return ops[1:] if ops and len(ops) > 1 else ops

    Runtime.ops_since = ops_since


def same_epoch():
    """重开之后没换 epoch：旧的序号看着还接得上。"""
    real = Runtime.__init__

    def __init__(self, meta, strokes, problem=None, epoch=None, *rest):
        real(self, meta, strokes, problem, "always-the-same", *rest)

    Runtime.__init__ = __init__
    # 白板打开着很多天时 Hub 会给它换一个新的，也要是同一个
    Hub.new_epoch = lambda *_args: "always-the-same"


def reordered():
    """改过的笔画跑到最上面。"""
    real = Runtime.apply

    def apply(self, raw, *args, **kwargs):
        op, reason = real(self, raw, *args, **kwargs)
        if op is not None and op["op"] == "update":
            for stroke in op["strokes"]:
                stroke["n"], self.next_n = self.next_n, self.next_n + 1
        return op, reason

    Runtime.apply = apply


def forgetful():
    """收过哪些操作没有和内容一起存盘：重开之后重发的又做一遍。"""
    real = storage.FileStorage.write_file
    storage.FileStorage.write_file = lambda self, meta, strokes, skip=None, _cids=(): real(self, meta, strokes, skip)


def lying():
    """设备重连时问哪些收过了，服务端都说收过了：没收过的设备也不再发。"""
    real = Hub.send

    async def send(self, conn, message):
        if message.get("applied") is not None:
            message = {**message, "applied": [cid for cid, owner in self._claimed.items() if owner is conn]}
        await real(self, conn, message)

    Hub.send = send


SAVING = (unsaved, failed_is_saved, saved_too_much, torn, forgetful)
SYNCING = (twice, half, unheard, short, same_epoch, reordered, lying)
BREAKAGES = {one.__name__: one for one in (*SAVING, *SYNCING)}


def install_from_env() -> None:
    name = os.environ.get("WB_BREAK")
    if name:
        BREAKAGES[name]()
