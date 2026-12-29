"""同步内核的 Python 绑定（原型）：用标准库的 ctypes 调 include/whiteboard_kernel.h，不用另外装东西。

:class:`Kernel` 是一个白板库，方法和 docs/backlog/034-decoupling.md 的同步内核接缝一样。编译和找库的办法见
kernel/README.zh-CN.md。"""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import sys
from ctypes import POINTER, c_bool, c_char_p, c_int32, c_size_t, c_uint16, c_uint64, c_void_p
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

log = logging.getLogger(__name__)

Json = Any
OK, NONE, FAILED = 0, 1, 2


class KernelError(RuntimeError):
    """内核说做不了，``str()`` 是原因。"""


class _Result(ctypes.Structure):
    _fields_ = [("status", c_int32), ("data", c_void_p), ("len", c_size_t)]


def _library() -> Path:
    given = os.environ.get("WB_KERNEL_LIB")
    if given:
        return Path(given)
    name = "libwhiteboard_kernel.dylib" if sys.platform == "darwin" else "libwhiteboard_kernel.so"
    target = os.environ.get("CARGO_TARGET_DIR") or Path(__file__).resolve().parent.parent / "target"
    return Path(target) / "release" / name


def _load() -> ctypes.CDLL:
    path = _library()
    if not path.exists():
        raise ImportError(f"没有编译好的内核：{path}。先在 kernel/ 里运行 cargo build --release")
    lib = ctypes.CDLL(os.fspath(path))
    texts = {
        "wbk_open_board": [c_char_p, c_char_p],
        "wbk_snapshot": [c_char_p],
        "wbk_apply": [c_char_p, c_char_p, c_char_p, c_char_p],
        "wbk_ops_since": [c_char_p, c_char_p, c_uint64],
        "wbk_boards": [],
        "wbk_edit_meta": [c_char_p, c_char_p, c_bool],
        "wbk_replace": [c_char_p, c_char_p, c_char_p],
        "wbk_edit_pages": [c_char_p, c_char_p, c_size_t],
        "wbk_delete": [c_char_p],
        "wbk_flush": [],
        "wbk_events": [],
        "wbk_have": [],
        "wbk_changes": [c_char_p, c_size_t],
        "wbk_merge": [c_char_p, c_size_t],
        "wbk_import": [c_char_p, c_char_p, c_size_t],
        "wbk_export": [c_char_p],
    }
    for name, args in texts.items():
        call = getattr(lib, name)
        call.argtypes, call.restype = [c_void_p, *args], _Result
    lib.wbk_open.argtypes, lib.wbk_open.restype = [c_char_p, POINTER(_Result)], c_void_p
    lib.wbk_close.argtypes, lib.wbk_close.restype = [c_void_p], None
    lib.wbk_free.argtypes, lib.wbk_free.restype = [_Result], None
    lib.wbk_host_open.argtypes, lib.wbk_host_open.restype = [c_char_p, c_char_p, POINTER(_Result)], c_void_p
    lib.wbk_host_close.argtypes, lib.wbk_host_close.restype = [c_void_p], None
    lib.wbk_host_connect.argtypes, lib.wbk_host_connect.restype = [c_void_p], c_uint64
    for name, args in {
        "wbk_host_gone": [c_uint64],
        "wbk_host_receive": [c_uint64, c_char_p],
        "wbk_host_next": [POINTER(c_uint64)],
        "wbk_host_flush": [],
        "wbk_host_request": [c_char_p, c_char_p, c_char_p, c_size_t, POINTER(c_uint16)],
    }.items():
        call = getattr(lib, name)
        call.argtypes, call.restype = [c_void_p, *args], _Result
    lib.wbk_pdf_export.argtypes = [c_char_p, c_size_t, c_char_p, c_size_t, c_char_p]
    lib.wbk_pdf_export.restype = _Result
    lib.wbk_peer_open.argtypes, lib.wbk_peer_open.restype = [c_char_p, POINTER(_Result)], c_void_p
    lib.wbk_peer_close.argtypes, lib.wbk_peer_close.restype = [c_void_p], None
    lib.wbk_answer.argtypes, lib.wbk_answer.restype = [c_void_p, c_char_p, c_size_t], None
    lib.wbk_host_sync.argtypes, lib.wbk_host_sync.restype = [c_void_p, c_void_p, c_size_t, _Ask, c_void_p], _Result
    lib.wbk_peer_progress.argtypes, lib.wbk_peer_progress.restype = [c_void_p, POINTER(c_size_t)], c_size_t
    return lib


_Ask = ctypes.CFUNCTYPE(c_uint16, c_void_p, c_char_p, c_char_p, c_void_p, c_size_t, c_void_p)
_lib = _load()


def _take(result: _Result) -> Optional[bytes]:
    data = ctypes.string_at(result.data, result.len) if result.len else b""
    status = result.status
    _lib.wbk_free(result)
    if status == FAILED:
        raise KernelError(data.decode("utf-8", "replace"))
    return data if status == OK else None


def _text(value: str) -> bytes:
    blob = value.encode("utf-8")
    if b"\0" in blob:
        raise ValueError("文字里有零字节")  # C 那边会当成结尾，后面的就悄悄没了
    return blob


def _json(value: Json) -> bytes:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


class Kernel:
    """一个目录里的全部白板。

    方法都在事件循环上调用；只有存盘放到别的线程，写盘时照样能应用操作。交出去的都是新解出来的值，
    改它们不影响内核。事件（:meth:`on`）在引起它的那次调用返回之前，在事件循环上发出。
    """

    def __init__(self, root: Path, autosave: Optional[float] = None):
        problem = _Result()
        self._handle = _lib.wbk_open(os.fsencode(root), ctypes.byref(problem))
        _take(problem)
        self._listeners: Dict[str, List[Callable[..., None]]] = {}
        self._saving = asyncio.Lock()
        self._save_again = False
        self._soon: Optional[asyncio.Task] = None
        self._autosave = asyncio.ensure_future(self._keep_saving(autosave)) if autosave else None

    def _call(self, name: str, *args: Any) -> Optional[bytes]:
        if self._handle is None:
            raise KernelError("内核已经关掉了")
        return _take(getattr(_lib, name)(self._handle, *args))

    def _get(self, name: str, *args: Any) -> Json:
        data = self._call(name, *args)
        return None if data is None else json.loads(data)

    # ------------------------------------------------------------ 事件

    def on(self, event: str, callback: Callable[..., None]) -> None:
        """``changed(board, op)``、``saved(board, seq)``、``failed(board, reason)``、``reset(board)``。

        ``reset``：和别的设备合并之后序号接不上了，显示这块白板的连接要重取整块。"""
        if event not in ("changed", "saved", "failed", "reset"):
            raise ValueError(f"没有这种事件：{event}")
        self._listeners.setdefault(event, []).append(callback)

    def _announce(self) -> None:
        for name, board, what in self._get("wbk_events"):
            for callback in self._listeners.get(name, []):
                args = (board,) if name == "reset" else (board, what)
                try:
                    callback(*args)
                except Exception:  # noqa: BLE001 - 一个听的人出错，不能让别的听不到，也不能让操作失败
                    log.exception("Kernel._announce：处理 %s 的回调出错", name)

    # ------------------------------------------------------------ 一块白板

    async def open(self, board: str, create: Optional[Dict[str, Json]] = None) -> Optional[Dict[str, Json]]:
        return self._get("wbk_open_board", _text(board), None if create is None else _json(create))

    async def snapshot(self, board: str) -> Optional[Dict[str, Json]]:
        return self._get("wbk_snapshot", _text(board))

    async def apply(self, board: str, cid: str, op: Json, before: Optional[Dict[str, Json]] = None) -> Dict[str, Json]:
        """返回回执 ``{"status", "seq", "op", "reason"}``。"""
        await asyncio.sleep(0)  # 一直有人写的时候，也让自动保存和别的连接轮得到
        seen = None if before is None else _json(before)
        receipt = self._get("wbk_apply", _text(board), _text(cid), _json(op), seen)
        self._announce()
        if receipt["status"] == "applied" and receipt["op"]["op"] == "meta":
            self._save_soon()
        return receipt

    async def ops_since(self, board: str, epoch: str, seq: int) -> Optional[List[Json]]:
        return self._get("wbk_ops_since", _text(board), _text(epoch), seq)

    async def boards(self) -> Dict[str, Json]:
        return self._get("wbk_boards")

    async def edit_meta(self, board: str, patch: Json, quiet: bool = False) -> Optional[Json]:
        meta = self._get("wbk_edit_meta", _text(board), _json(patch), quiet)
        self._announce()
        if meta is not None:
            self._save_soon()
        return meta

    async def replace(self, board: str, meta: Json, strokes: List[Json]) -> Optional[Json]:
        done = self._get("wbk_replace", _text(board), _json(meta), _json(strokes))
        if done is not None:
            self._save_soon()
        return done

    async def edit_pages(self, board: str, action: str, page: int) -> Optional[Json]:
        """文档板插入（``insert-before``、``insert-after``）或删除（``delete``）一页空白，``page`` 从 0 起。

        返回新的元数据，网页要重取整块；做不了（没有这一页、删原件的页、页太多）返回 None。"""
        meta = self._get("wbk_edit_pages", _text(board), _text(action), page) if page >= 0 else None
        if meta is not None:
            self._save_soon()
        return meta

    async def delete(self, board: str) -> bool:
        return self._call("wbk_delete", _text(board)) is not None

    # ------------------------------------------------------------ 存盘

    async def flush(self) -> Dict[str, str]:
        async with self._saving:
            # ctypes 调用期间不占着 GIL，别的照常跑
            failed = await asyncio.get_running_loop().run_in_executor(None, self._get, "wbk_flush")
            self._announce()
        return failed

    def _save_soon(self) -> None:
        """改了名字、文件夹、版面：不等自动保存。只接上改了的那一段，很快；正在存的话存完马上再存一次。"""
        self._save_again = True
        if self._soon is None or self._soon.done():
            self._soon = asyncio.ensure_future(self._save_until_done())

    async def _save_until_done(self) -> None:
        while self._save_again:
            self._save_again = False
            try:
                failed = await self.flush()
            except KernelError:
                log.exception("Kernel._save_soon：存盘出错，等自动保存再试")
                return
            for board, reason in failed.items():
                log.warning("Kernel._save_soon：%s 没存上（%s），等自动保存再试", board, reason)

    async def _keep_saving(self, seconds: float) -> None:
        while True:
            await asyncio.sleep(seconds)
            try:
                failed = await self.flush()
            except KernelError:
                log.exception("Kernel._keep_saving：存盘出错，%s 秒后再试", seconds)
                continue
            for board, reason in failed.items():
                log.warning("Kernel._keep_saving：%s 没存上（%s），%s 秒后再试", board, reason, seconds)

    async def close(self, save: bool = True) -> None:
        """``save`` 为假：不再存盘就关，和断电一样，测试用。已经开始存的那次照样写完。"""
        if self._handle is None:
            return
        if self._autosave:
            self._autosave.cancel()
        if self._soon:
            await self._soon
        if save:
            await self.flush()
        async with self._saving:  # 等正在写的那次写完，才能放掉
            handle, self._handle = self._handle, None
            _lib.wbk_close(handle)

    # ------------------------------------------------------------ 设备之间、.wbz

    async def have(self) -> bytes:
        return self._call("wbk_have") or b""

    async def changes(self, have: bytes) -> bytes:
        """对方缺的，什么都不缺时是空的。"""
        return self._call("wbk_changes", have, len(have)) or b""

    async def merge(self, changes: bytes) -> List[str]:
        """返回合不进去的原因，全合进去了是空的。"""
        refused = self._get("wbk_merge", changes, len(changes))
        self._announce()
        return refused

    async def import_wbz(self, board: str, blob: bytes) -> None:
        self._call("wbk_import", _text(board), blob, len(blob))

    async def export_wbz(self, board: str) -> Optional[bytes]:
        return self._call("wbk_export", _text(board))


def pdf_export(original: bytes, drawn: bytes, pages: List[Json]) -> bytes:
    """原件的几页，加上 ``drawn`` 里画好的笔迹（src/pdf.rs）。"""
    return _take(_lib.wbk_pdf_export(original, len(original), drawn, len(drawn), _json(pages))) or b""


class Host:
    """iPad 自己的白板库（src/host.rs）：网页的每条消息、每个请求由它回答。

    :meth:`connect`、:meth:`receive`、:meth:`gone`、:meth:`flush`、:meth:`request` 之后，要发出去的用
    :meth:`outgoing` 取。"""

    def __init__(self, root: Path, about: Json):
        problem = _Result()
        self._handle = _lib.wbk_host_open(os.fsencode(root), _json(about), ctypes.byref(problem))
        _take(problem)

    def connect(self) -> int:
        return _lib.wbk_host_connect(self._handle)

    def gone(self, conn: int) -> None:
        _take(_lib.wbk_host_gone(self._handle, conn))

    def receive(self, conn: int, words: str) -> None:
        _take(_lib.wbk_host_receive(self._handle, conn, _text(words)))

    def outgoing(self) -> Iterator[Tuple[int, Optional[str]]]:
        """``(给哪条连接, 说什么)``；None 是断开它。"""
        conn = c_uint64()
        while (words := _take(_lib.wbk_host_next(self._handle, ctypes.byref(conn)))) is not None:
            yield conn.value, words.decode("utf-8") or None

    def flush(self) -> bool:
        return _take(_lib.wbk_host_flush(self._handle)) is not None

    def request(self, method: str, path: str, body: bytes = b"") -> Tuple[int, str, bytes]:
        """返回 ``(状态码, 类型, 内容)``。"""
        status = c_uint16()
        args = (_text(method), _text(path), body, len(body), ctypes.byref(status))
        kind, _, content = (_take(_lib.wbk_host_request(self._handle, *args)) or b"").partition(b"\n")
        return status.value, kind.decode(), content

    def sync(
        self, peer: "Peer", ask: Callable[[str, str, bytes], Tuple[int, bytes]], files: int = 0
    ) -> Dict[str, Json]:
        """和配对的 Mac 同步一轮。``ask(方法, 路径, 内容)`` 返回 ``(状态码, 内容)``，连不上是 0；在调用的线程上。

        ``files`` 不是 0 时不看白板，去要缺的原件和图片，最多这么多个。"""

        def call(_context, method, path, body, length, answer):
            try:
                status, content = ask(method.decode(), path.decode(), ctypes.string_at(body, length) if length else b"")
            except Exception:  # noqa: BLE001 - 异常过不了 C 这一层
                log.exception("Host.sync：发请求的一方出错")
                return 0
            _lib.wbk_answer(answer, content, len(content))
            return status

        return json.loads(_take(_lib.wbk_host_sync(self._handle, peer.handle, files, _Ask(call), None)) or b"null")

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            _lib.wbk_host_close(handle)


class Peer:
    """和一台 Mac 的一个白板库同步用的记录（src/peer.rs）。"""

    def __init__(self, root: Path):
        problem = _Result()
        self.handle = _lib.wbk_peer_open(os.fsencode(root), ctypes.byref(problem))
        _take(problem)

    @property
    def progress(self) -> Tuple[int, int]:
        """这一轮看过几块、一共几块。"""
        total = c_size_t()
        return _lib.wbk_peer_progress(self.handle, ctypes.byref(total)), total.value

    def close(self) -> None:
        handle, self.handle = self.handle, None
        if handle is not None:
            _lib.wbk_peer_close(handle)
