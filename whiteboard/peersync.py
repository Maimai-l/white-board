"""和配对的 iPad 同步：Mac 这一边（docs/backlog/041-ipad-offline.md 第 5 步）。

合并都由 iPad 上的内核做（kernel/src/peer.rs），这里只保证两件事：

* 给出去的内容已经存进白板文件。iPad 不会拿到断电之后又没有了的内容；
* 送来的一批整批做，存进文件才回答。批号和内容记在同一个文件里（白板文件的 ``cids``），没收到回答的 iPad
  下次看得出做过没有。

「哪一份文件」（``stamp``）对不上就不做，iPad 会拿现在的再来一遍。
"""

from __future__ import annotations

import asyncio
import json
import logging
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from inksync import models as core_models
from inksync import tempfiles
from inksync.storage import BoardFileError, atomic_write

from . import doc_pages, docs, models, pictures

if TYPE_CHECKING:
    from .hub import Hub

log = logging.getLogger(__name__)

# 彻底删除过的白板记最近这么多个：iPad 太久没来、已经挤掉的，会把那块白板送回来
MAX_PURGED = 5000


class Refused(Exception):
    """不做。``status`` 是给 iPad 的状态码，``missing`` 是还缺哪些文件。"""

    def __init__(self, status: int, why: str, missing: Tuple[str, ...] = ()):
        super().__init__(why)
        self.status, self.missing = status, missing


class Shared:
    """这个白板库的编号，和彻底删除过哪些白板。存在存储目录的 ``sync.json`` 里，换了存储目录就是另一个库。"""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "sync.json"
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:  # 忽略：还没有和谁同步过，也没有彻底删除过白板
            raw = {}
        except (OSError, ValueError) as exc:
            log.error("peersync.Shared：%s 读不出来，当成一个新的白板库：%s", self.path, exc)
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        purged = raw.get("purged")
        known = raw.get("library")
        self.library: str = known if core_models.is_board_id(known) else ""
        self.purged: List[str] = [one for one in purged if isinstance(one, str)] if isinstance(purged, list) else []

    def id(self) -> str:
        """白板库的编号，第一次问的时候才定。"""
        if not self.library:
            self.library = core_models.new_id()
            self._save()
        return self.library

    def purge(self, board_id: str) -> None:
        self.purged = [*(one for one in self.purged if one != board_id), board_id][-MAX_PURGED:]
        self._save()

    def bring_back(self, board_id: str) -> None:
        if board_id in self.purged:
            self.purged.remove(board_id)
            self._save()

    def _save(self) -> None:
        body = json.dumps({"library": self.library, "purged": self.purged}).encode()
        try:
            atomic_write(self.path, body)
        except OSError as exc:
            # 少记一次：那块白板可能会从 iPad 上回来，不会丢东西
            log.error("peersync.Shared：%s 存不下：%s", self.path, exc)


def listing(hub: "Hub") -> Dict[str, Any]:
    """有哪些白板，各是哪一份文件（工作线程外，只看文件的大小和时间）。"""
    boards = {}
    for meta in hub.store.list_metas():
        hub.shared.bring_back(meta["id"])  # 从备份里放回来的：以后文件再不见，不能还当成彻底删除过
        runtime = hub.core.runtime(meta["id"])
        waiting = "+" if runtime is not None and runtime.dirty else ""
        boards[meta["id"]] = (hub.store.core.stamp(meta["id"]) or "") + waiting
    return {"library": hub.shared.id(), "boards": boards, "purged": hub.shared.purged}


async def fetch(hub: "Hub", board_id: str) -> Tuple[Dict[str, Any], bytes]:
    """一块白板存好的文件：``({"stamp", "marks", "cids"}, 内容)``。"""
    if not hub.core.exists(board_id) or hub.core.is_transient(board_id):
        raise Refused(404, "没有这块白板")
    runtime = hub.core.runtime(board_id)
    if runtime is not None and runtime.locked:
        raise Refused(423, "白板没有读全")
    if not await hub.core.persist(board_id):
        raise Refused(507, "白板没有存上")
    try:
        try:
            stamp, marks, cids, data = await asyncio.to_thread(hub.store.core.whole_file, board_id)
        except FileNotFoundError:
            runtime = hub.core.runtime(board_id)
            if runtime is None or not hub.store.core.root.is_dir():
                raise
            log.warning("peersync.fetch：白板 %s 的文件不见了，照内存里的重新写出", board_id)
            runtime.unsave()
            if not await hub.core.persist(board_id):
                raise Refused(507, "白板没有存上") from None
            stamp, marks, cids, data = await asyncio.to_thread(hub.store.core.whole_file, board_id)
    except (OSError, ValueError, BoardFileError) as exc:
        log.warning("peersync.fetch：白板 %s 的文件读不出来：%s", board_id, exc)
        raise Refused(423, "白板没有读全") from exc
    return {"stamp": stamp, "marks": marks, "cids": cids}, data


def _missing(hub: "Hub", strokes: Any, meta: Any = None) -> Tuple[str, ...]:
    """这些内容用到、这里还没有的文件。"""
    out = []
    if isinstance(meta, dict) and models.doc_of(meta) is not None and hub.store.doc_path(meta["id"]) is None:
        out.append(f"doc-{meta['id']}")
    for one in strokes if isinstance(strokes, list) else []:
        src = one.get("src") if isinstance(one, dict) and one.get("tool") == pictures.TOOL else None
        if isinstance(src, str) and pictures.NAME_RE.fullmatch(src) and not hub.store.pictures.hold(src):
            out.append(src)
    return tuple(dict.fromkeys(out))


def _need_files(hub: "Hub", without: Tuple[str, ...], strokes: Any, meta: Any = None) -> None:
    missing = tuple(one for one in _missing(hub, strokes, meta) if one not in without)
    if missing:
        raise Refused(424, "缺文件", missing)


def _cids(raw: Any) -> List[str]:
    """iPad 收过、并在这里面的操作编号：网页换到这边连，会把刚发过的再发一遍。"""
    return [one for one in raw if isinstance(one, str) and 0 < len(one) <= 80] if isinstance(raw, list) else []


def _tags(strokes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"id": one["id"], **{key: one.get(key) for key in core_models.MARKS}} for one in strokes]


async def apply(hub: "Hub", board_id: str, asked: Dict[str, Any], without: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """做 iPad 送来的一批（:func:`Board::steps_to` 的结果），返回存好之后是哪一份。``without``：iPad 也没有的文件，
    缺着它们照样收。"""
    cid, base = asked.get("cid"), asked.get("base")
    put, remove, patch = asked.get("put") or [], asked.get("remove") or [], asked.get("meta") or {}
    if not isinstance(cid, str) or not isinstance(base, str):
        raise Refused(400, "没有批号")
    if put and core_models.incoming_strokes(put) is None:
        raise Refused(400, "内容不合法")
    _need_files(hub, without, put)
    runtime = await hub.core.load(board_id) if hub.core.exists(board_id) else None
    if runtime is None or hub.core.is_transient(board_id):
        raise Refused(404, "没有这块白板")
    if runtime.locked:
        raise Refused(423, "白板没有读全")
    if runtime.dirty or runtime.saving is not None or hub.store.core.stamp(board_id) != base:
        raise Refused(409, "白板又变了")
    if hub.store.core.look(board_id) is not None:
        raise Refused(409, "白板的文件刚换过，内存里的还不是它")
    previous = hub.current_id
    if asked.get("delete") is True:
        log.info("peersync.apply：iPad 上彻底删除了白板 %s", board_id)
        await hub.delete_board(board_id)
        await hub.ensure_current()
        await hub.announce(previous)
        return {"stamp": "", "mark": ""}
    try:
        steps = [_page_step(step) for step in asked.get("pages") or []]
        # 在复印件上看一遍做不做得了，也看看哪几样会跟着删掉的页一起没了：还要的得放回来
        meta, strokes = runtime.meta, runtime.stroke_list()
        for step in steps:
            meta, strokes, _moved = doc_pages.change(meta, strokes, *step)
    except (doc_pages.PageError, TypeError, ValueError, IndexError) as exc:
        log.warning("peersync.apply：白板 %s 的页改不了：%s", board_id, exc)
        raise Refused(409, "页改不了") from exc
    there = {one["id"] for one in strokes}
    here = [one for one in put if one["id"] in there]
    fresh = [one for one in put if one["id"] not in there]
    ops: List[Dict[str, Any]] = [{"op": "remove", "ids": remove}] if remove else []
    ops += [{"op": "update", "strokes": here}] if here else []
    ops += [{"op": "restore", "strokes": fresh}] if fresh else []
    ops += [{"op": "tag", "tags": _tags(put)}] if put else []
    ops += [{"op": "meta", "meta": patch}] if patch else []
    try:
        rebuild = [partial(_change_pages, step) for step in steps]
        version = await hub.core.apply_batch(board_id, ops, cid, _cids(asked.get("cids")), rebuild)
    except ValueError as exc:
        raise Refused(400, f"不收：{exc}") from exc
    if patch:
        _register_folder(hub, board_id)
        await hub.ensure_current()
        await hub.announce(previous)
    return await _saved(hub, board_id, version)


def _change_pages(step: Tuple[Any, ...], meta: Dict[str, Any], strokes: List[Dict[str, Any]]) -> Tuple[Any, ...]:
    return doc_pages.change(meta, strokes, *step)


def _page_step(step: List[Any]) -> Tuple[str, int, Optional[Tuple[float, float]]]:
    if step[0] == "delete":
        return "delete", int(step[1]), None
    _insert, at, width, height = step
    # 插在最前面是「第一页的前面」，别的都是「前一页的后面」
    return "insert-after" if at else "insert-before", max(0, int(at) - 1), (float(width), float(height))


async def create(hub: "Hub", board_id: str, data: bytes, without: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """iPad 上有、这里没有的一块：整块收下，编号不变。里面的操作编号（这一批的也在）跟着内容一次存下。"""
    if not core_models.is_board_id(board_id):
        raise Refused(400, "编号不合法")
    if hub.core.is_transient(board_id) or hub.store.core.get_meta(board_id) is not None:
        raise Refused(409, "已经有这块白板了")  # 文件不见了的那种不算：正好补上
    storage = hub.store.core
    try:
        payload, _raw = storage._open(data)
    except (ValueError, OSError, BoardFileError) as exc:
        raise Refused(400, "文件读不出来") from exc
    meta = {**(payload.get("meta") if isinstance(payload.get("meta"), dict) else {}), "id": board_id}
    _need_files(hub, without, payload.get("strokes"), meta)
    try:
        with tempfiles.beside(storage.board_path(board_id)) as tmp:
            Path(tmp).write_bytes(data)
            await hub.core.adopt(Path(tmp), board_id, cids=True)
    except (OSError, BoardFileError) as exc:
        log.error("peersync.create：白板 %s 收不下：%s", board_id, exc)
        raise Refused(400 if isinstance(exc, BoardFileError) else 507, "收不下") from exc
    hub.shared.bring_back(board_id)
    hub.store.put_front(board_id)
    _register_folder(hub, board_id)
    await hub.broadcast_boards()
    log.info("peersync.create：收下 iPad 上的白板 %s", board_id)
    return await _saved(hub, board_id)


def _register_folder(hub: "Hub", board_id: str) -> None:
    meta = hub.core.board_meta(board_id)
    folder = models.folder_of(meta) if meta else ""
    if folder and models.trashed_at(meta) is None and folder not in hub.store.folders():
        hub.store.create_folder(folder)


async def _saved(hub: "Hub", board_id: str, version: int = 0) -> Dict[str, Any]:
    """存好，回答是哪一份。``version`` 是做完这一批那一刻的：之后别人又写了的话，文件里就不只是 iPad 知道的
    那些，不说是哪一份，它下次照样会来要。"""
    if not await hub.core.persist(board_id):
        raise Refused(507, "没有存上")
    storage = hub.store.core
    runtime = hub.core.runtime(board_id)
    if runtime is not None and (runtime.dirty or runtime.version != version):
        return {"stamp": "", "mark": storage.last_mark(board_id)}
    return {"stamp": storage.stamp(board_id) or "", "mark": storage.last_mark(board_id)}


# ------------------------------------------------------------ 原件和图片


def file_path(hub: "Hub", name: str) -> Optional[Path]:
    """``doc-<白板编号>`` 是文档板的原件，40 个十六进制字符是图片。"""
    if name.startswith("doc-"):
        return hub.store.doc_path(name[4:])
    return hub.store.pictures.path(name) if pictures.NAME_RE.fullmatch(name) else None


def take_file(hub: "Hub", name: str, suffix: str, data: bytes) -> None:
    """收下 iPad 送来的原件或图片（工作线程）。原件已经有了就不动。"""
    if pictures.NAME_RE.fullmatch(name):
        if not hub.store.pictures.take(name, data):
            raise Refused(400, "图片不完整")
        return
    board_id = name[4:] if name.startswith("doc-") else ""
    if not core_models.is_board_id(board_id) or suffix not in docs.SUFFIXES or not data:
        raise Refused(400, "文件名不合法")
    if hub.store.doc_path(board_id) is None:
        atomic_write(hub.store.docs_dir / f"{board_id}{suffix}", data)
