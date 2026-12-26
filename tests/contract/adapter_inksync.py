"""把契约接到现在的实现（packages/inksync 的 Hub 和 FileStorage）。只翻译，不补救，见 seams.py。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from inksync import FileStorage, Hub
from inksync.hub import Conn
from inksync.policy import Principal

from seams import Commit, Document, Kernel, Receipt, Snapshot, Storage


class _Ear:
    """回执发到这里。"""

    def __init__(self) -> None:
        self.heard: List[Dict[str, Any]] = []

    async def send_json(self, message: Dict[str, Any]) -> None:
        self.heard.append(message)


class InksyncKernel(Kernel):
    def __init__(self, root: Path, autosave: Optional[float]):
        self.hub = Hub(FileStorage(root), autosave=autosave or 3600)
        # 某一刻的（改动计数，seq）。Hub 说存到了哪个改动计数，据此换算成存到了哪个 seq
        self._marks: Dict[str, List[tuple]] = {}
        self.hub.on("changed", lambda board, _meta, _op: self._mark(board))
        if autosave:
            self.hub.start()

    def _mark(self, board: str) -> None:
        runtime = self.hub.runtime(board)
        if runtime is not None:
            self._marks.setdefault(board, []).append((runtime.version, runtime.seq))

    def _conn(self, board: Optional[str]) -> Conn:
        conn = Conn(self.hub, "contract", _Ear(), Principal(id=None, local=True))
        conn.board = board
        return conn

    async def open(self, board, create=None):
        conn = self._conn(None)
        return None if await self.hub.admit(conn, board, create) else await self.snapshot(board)

    async def snapshot(self, board):
        runtime = await self.hub.load(board)
        if runtime is None:
            return None
        message = self.hub.snapshot(self._conn(board), runtime)
        return Snapshot(message["board"], message["strokes"], message["seq"], message["epoch"], message["locked"])

    async def apply(self, board, cid, op, before=None):
        conn = self._conn(board)
        conn.asks = True  # 和现在的页面一样：断线重连时会问哪些收过了（Hub._seen）
        await self.hub.handle_op(conn, board, op, cid, base=before)
        self._mark(board)
        (ack,) = conn.ws.heard
        if ack.get("rejected"):
            return Receipt("rejected", ack["seq"], reason=ack["rejected"])
        return Receipt("applied" if ack.get("op") else "unchanged", ack["seq"], op=ack.get("op"))

    async def ops_since(self, board, epoch, seq):
        runtime = await self.hub.load(board)
        return runtime.ops_since(seq) if runtime is not None and runtime.epoch == epoch else None

    async def boards(self):
        return {meta["id"]: meta for meta in self.hub.list_boards(limit=None)}

    async def edit_meta(self, board, patch, quiet=False):
        meta = await self.hub.edit_meta(board, patch, quiet=quiet)
        self._mark(board)
        return meta

    async def replace(self, board, meta, strokes):
        meta = await self.hub.replace_board(board, meta, strokes)
        self._mark(board)
        return meta

    async def flush(self):
        await self.hub.flush()
        # Hub.flush 只说有没有没存上的（unsaved），哪几块从「还有没存的改动」推出来
        behind = [board for board in self.hub.loaded() if self.hub.runtime(board).dirty]
        return {board: "没存上" for board in behind}

    def on(self, event: str, callback: Callable[..., None]) -> None:
        if event == "changed":
            self.hub.on(event, lambda board, _meta, op: callback(board, op))
        elif event == "saved":

            def saved(board: str, _meta: Dict[str, Any]) -> None:
                done = self.hub.runtime(board).saved_version
                callback(board, max((seq for version, seq in self._marks.get(board, []) if version <= done), default=0))

            self.hub.on(event, saved)
        else:
            self.hub.on(event, callback)

    async def close(self) -> None:
        await self.hub.stop()
        self._release()

    async def crash(self) -> None:
        async def nothing() -> None:
            return None

        self.hub.flush = nothing  # stop 只停后台任务，不存盘
        await self.hub.stop()
        self._release()

    def _release(self) -> None:
        self.hub._io.shutdown(wait=True)
        self.hub.storage.close()


class InksyncStorage(Storage):
    def __init__(self, root: Path):
        self.store = FileStorage(root)

    def _version(self, board: str) -> Any:
        path = self.store.board_path(board)
        return path.stat().st_mtime_ns if path.exists() else None

    def boards(self):
        return {meta["id"]: meta for meta in self.store.list(limit=None)}

    def read(self, board):
        if not self.store.exists(board):
            return None
        meta, strokes, problem = self.store.read_file(board)
        return Document(meta, strokes, self._version(board), problem)

    def commit(self, board, meta, strokes, expected):
        # write_file 不收期望的版本，expected 用不上
        mtime = self.store.write_file({**meta, "id": board}, strokes)
        self.store.put_meta({**meta, "id": board}, mtime)
        self.store.flush()
        # 别处改过的那份另存之后由 take_copies 说出来；还没有它的版本是直接盖掉（A5）
        copies = getattr(self.store, "take_copies", list)()
        return Commit(self._version(board), bool(copies), copies[0]["id"] if copies else None)

    def delete(self, board):
        known = self.store.drop(board)
        self.store.delete_file(board)
        self.store.flush()
        return known

    def close(self):
        self.store.close()


def open_kernel(root: Path, autosave: Optional[float] = None) -> Kernel:
    """``autosave``：每隔这么多秒存一次；省略时只在 ``flush`` 和 ``close`` 时存。"""
    return InksyncKernel(root, autosave)


def open_storage(root: Path) -> Storage:
    """目录正被别人用着时抛异常。"""
    return InksyncStorage(root)


def storage_child(root: Path) -> List[str]:
    """另起一个进程打开 ``root`` 的命令（环境变量 PYTHONPATH 由调用方给）：打开了就打印 ``opened``，一直占着直到标准输入关掉；
    打不开打印 ``refused``。"""
    return [sys.executable, os.fspath(Path(__file__).resolve()), os.fspath(root)]


if __name__ == "__main__":
    try:
        storage = open_storage(Path(sys.argv[1]))
    except Exception as exc:  # noqa: BLE001 - 契约只要求拒绝并说明原因，不管是哪种异常
        print("refused", exc, flush=True)
    else:
        print("opened", flush=True)
        sys.stdin.read()
        storage.close()
