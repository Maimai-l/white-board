"""文档板：导入（上传、暂存选页、Mac 上打开的本地文件）、加删空白页、渲染页面和封面。

服务端读 PDF、渲染页面都从这里走，导出在 ``routes/export.py``。用到 pdfium 的部分在子进程里（``docproc``）。
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional, Tuple
from weakref import WeakValueDictionary

from aiohttp import web

from .. import doc_pages, docproc, models, netinfo
from ..hub import Hub
from .access import granted, require
from .common import HUB_KEY, log, read_body

MAX_DOC_BYTES = 256 * 1024 * 1024
# 一份原件同时最多渲染两页：渲染走线程池，再多也只是互相抢 CPU。
RENDER_LIMIT = 2
# 所有原件加起来最多这么多页：一份 PDF 画不动、占满自己的两个，别的白板的页面照常画
RENDER_TOTAL = 4


class RenderSlots:
    """渲染时占着的名额：``async with slots.of(原件的路径, 哪一页)``。

    同一页要好几种清晰度时一张一张来，只占一个名额：画不动的一页不会占满这份原件的，别的页照常画。
    """

    def __init__(self) -> None:
        self._total = asyncio.Semaphore(RENDER_TOTAL)
        self._files: "WeakValueDictionary[str, asyncio.Semaphore]" = WeakValueDictionary()
        self._pages: "WeakValueDictionary[Tuple, asyncio.Semaphore]" = WeakValueDictionary()

    @asynccontextmanager
    async def of(self, path: Path, page: Optional[int] = None) -> AsyncIterator[None]:
        one = self._pages.setdefault((str(path), page), asyncio.Semaphore(1))
        mine = self._files.setdefault(str(path), asyncio.Semaphore(RENDER_LIMIT))
        async with one, mine, self._total:
            yield


# 只有这个文件用：页面、暂存的缩略图、封面、量字号共用这几个名额
RENDER_KEY: "web.AppKey[RenderSlots]" = web.AppKey("render_slots", RenderSlots)
# 文档板每页正文字号的缓存（键里带着原件的修改时间和页的对应关系）。也只有这个文件用
TEXT_SIZE_KEY: "web.AppKey[dict]" = web.AppKey("text_sizes")
# docproc.reopen() 给的，停下时交回去
READING_KEY: "web.AppKey[threading.Event]" = web.AppKey("reading", threading.Event)


def _picks_its_own(request: web.Request) -> bool:
    """同 ``Hub.on_its_own``，问的是发请求的设备：它建的白板只有它自己去打开。"""
    if request.app[HUB_KEY].together or netinfo.is_local_request(request):
        return False
    return "manage" in granted(request)


async def handle_doc_upload(request: web.Request) -> web.Response:
    """上传一份 PDF / 图片，新建文档板并切过去。"""
    require(request, "manage")  # 建板算管理操作
    hub: Hub = request.app[HUB_KEY]
    filename = request.query.get("name") or request.headers.get("X-Filename") or ""
    # 在某个文件夹里导入的原件，新建出来的文档板就落在那个文件夹里
    folder = models.sanitize_folder(request.query.get("folder"))
    body = await read_body(request, MAX_DOC_BYTES)
    try:
        meta, total = await _create_doc(hub, body, filename, folder, own=_picks_its_own(request))
    except OpenFileError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    # total：原件一共有几页。比板上的页多，说明超过了上限只导入了前面的，页面据此提示
    return web.json_response({"board": meta, "total": total})


async def handle_doc_pages_change(request: web.Request) -> web.Response:
    """``POST /api/board/<id>/pages``：文档板插入或删除空白页。

    请求体 ``{"action": "insert-after" | "insert-before" | "delete", "page": 页码（从 0 起）}``。
    动的是白板的结构，和新建、整理白板一样要管理白板的权限。改好之后所有显示这块白板的
    设备收到整块白板。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    try:
        body = await request.json(loads=models.parse_json)
    except (ValueError, UnicodeDecodeError) as exc:
        raise web.HTTPBadRequest(text="请求不是 JSON") from exc
    action = body.get("action") if isinstance(body, dict) else None
    page = body.get("page") if isinstance(body, dict) else None
    if not isinstance(page, int) or isinstance(page, bool):
        raise web.HTTPBadRequest(text="page 必须是整数")
    try:
        meta = await hub.change_doc_pages(board_id, str(action), page)
    except doc_pages.PageError as exc:
        log.warning("server.handle_doc_pages_change：白板 %s %s 第 %s 页没做成：%s", board_id, action, page, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response({"board": meta})


async def handle_doc_stage(request: web.Request) -> web.Response:
    """``POST /api/doc/stage?name=…``：先暂存一份原件，回复页数和每页尺寸，给导入对话框选页。

    选好之后 ``POST /api/doc/stage/<id>`` 建板，取消就 ``DELETE``；一小时没动静自己丢掉。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    filename = request.query.get("name") or ""
    body = await read_body(request, MAX_DOC_BYTES)
    from .. import docs

    try:
        prepared = await asyncio.to_thread(hub.stage_doc, body, filename)
    except docs.DocError as exc:
        log.warning("server.handle_doc_stage：暂存 %s 失败：%s", filename, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 坏文件不该把服务端带崩
        log.exception("server.handle_doc_stage：暂存 %s 出错", filename)
        raise web.HTTPBadRequest(text="文件读不出来") from exc
    return web.json_response(staged_reply(prepared, filename))


def staged_reply(prepared: Dict[str, Any], filename: str) -> Dict[str, Any]:
    """暂存的回复：给导入对话框用的页数和每页尺寸。"""
    info = prepared["info"]
    return {
        "stage": prepared["id"],
        "name": info.get("name") or filename,
        "type": info["type"],
        "total": info["total"],
        "pages": info["pages"],
    }


async def stage_local_file(hub: Hub, path: Path) -> Dict[str, Any]:
    """Mac 上从访达交过来的 PDF：暂存起来，由页面弹出导入对话框选页。"""
    from .. import docs

    try:
        body = await asyncio.to_thread(path.read_bytes)
        prepared = await asyncio.to_thread(hub.stage_doc, body, path.name)
    except OSError as exc:
        raise OpenFileError(f"文件打不开：{exc.strerror or exc}") from exc
    except docs.DocError as exc:
        raise OpenFileError(str(exc)) from exc
    if len(prepared["info"]["pages"]) <= 1:
        hub.drop_stage(prepared["id"])  # 只有一页不用选，调用方照旧直接建板
    return staged_reply(prepared, path.name)


async def handle_doc_stage_page(request: web.Request) -> web.Response:
    """``GET /api/doc/stage/<id>/<页码>?w=``：暂存原件的一页缩略图（JPEG）。"""
    require(request, "manage")
    from .. import docs

    hub: Hub = request.app[HUB_KEY]
    stage_id = request.match_info["stage_id"]
    path = hub.store.staged_path(stage_id) if stage_id in hub.staged else None
    if path is None:
        raise web.HTTPNotFound(text="暂存的文件已经过期")
    try:
        index = int(request.match_info["index"])
        width = max(80, min(int(request.query.get("w", "240")), 800))
    except ValueError as exc:
        raise web.HTTPBadRequest(text="页码不对") from exc
    try:
        async with request.app[RENDER_KEY].of(path, index):
            body, content_type = await asyncio.to_thread(docs.render_page, path, index, width)
    except docs.DocError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc
    return web.Response(body=body, content_type=content_type, headers={"Cache-Control": "private, max-age=3600"})


async def handle_doc_stage_create(request: web.Request) -> web.Response:
    """``POST /api/doc/stage/<id>``：用暂存的原件建文档板。

    请求体 ``{"pages": [原件页码…], "blanks": 每页后面加空白页, "folder": 文件夹}``，页码从 0 起。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    stage_id = request.match_info["stage_id"]
    try:
        body = await request.json(loads=models.parse_json)
    except (ValueError, UnicodeDecodeError) as exc:
        raise web.HTTPBadRequest(text="请求不是 JSON") from exc
    if not isinstance(body, dict) or not isinstance(body.get("pages"), list):
        raise web.HTTPBadRequest(text="pages 必须是页码列表")
    folder = models.sanitize_folder(body.get("folder"))
    previous = hub.current_id
    try:
        meta = await hub.create_from_stage(stage_id, body["pages"], blanks=body.get("blanks") is True, folder=folder)
    except doc_pages.PageError as exc:
        log.warning("server.handle_doc_stage_create：暂存 %s 建板没做成：%s", stage_id, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    await hub.settle(previous, _picks_its_own(request))
    return web.json_response({"board": meta})


async def handle_doc_stage_drop(request: web.Request) -> web.Response:
    """``DELETE /api/doc/stage/<id>``：导入对话框点了取消，暂存的原件删掉。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    hub.drop_stage(request.match_info["stage_id"])
    return web.json_response({"ok": True})


class OpenFileError(Exception):
    """文件打不开或不能建板。消息写进日志和接口的回复；界面上只说打不开哪个文件（docs/ui-text.md）。"""


async def _create_doc(
    hub: Hub, body: bytes, filename: str, folder: str, own: bool = False
) -> Tuple[Dict[str, Any], int]:
    """由一份 PDF / 图片新建文档板，放进 ``folder``（存在的话），并让所有设备切过去（``own`` 见 ``Hub.settle``）。

    返回新板的元数据和原件一共的页数。
    """
    from .. import docs

    try:
        # 读 PDF 可能要好一会儿，放到工作线程；建板要改索引和 hub 的状态，
        # 必须回到事件循环上做，否则会和自动保存、别的连接同时改同一份数据
        prepared = await asyncio.to_thread(hub.store.prepare_doc, body, filename)
        previous = hub.current_id
        meta = await hub.add_doc(prepared, folder)
    except docs.DocError as exc:
        log.warning("导入文档失败：%s", exc)
        raise OpenFileError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 坏文件不该把服务端带崩
        log.exception("导入文档出错")
        raise OpenFileError("文件读不出来") from exc
    await hub.settle(previous, own)
    return meta, int(prepared["info"].get("total") or len(prepared["info"]["pages"]))


async def _file_and_switch(hub: Hub, meta: Dict[str, Any], folder: str) -> Dict[str, Any]:
    if folder and folder in hub.store.folders():
        await hub.move_board(meta["id"], folder)
        meta = hub.core.board_meta(meta["id"]) or meta
    await hub.broadcast_switch()
    return meta


async def open_local_file(hub: Hub, path: Path, folder: str = "") -> Dict[str, Any]:
    """Mac 上用「打开方式」或双击打开的本地文件。

    * PDF / 图片：新建文档板，和拖进窗口相同；
    * 本存储目录里的 ``.wbz``：切到那块白板；
    * 其他 ``.wbz``（例如备份）：复制成一块新白板。

    新建的白板放进 ``folder``。出错时抛 :class:`OpenFileError`。复制来的白板另带 ``missing_pictures``：
    有几张图片没找到，白板上是灰框。
    """
    from .. import docs

    folder = models.sanitize_folder(folder)
    suffix = path.suffix.lower()
    if suffix in docs.IMPORT_SUFFIXES:
        try:
            size = path.stat().st_size
            if size > MAX_DOC_BYTES:
                raise OpenFileError(f"文件太大（上限 {MAX_DOC_BYTES // (1024 * 1024)} MB）")
            body = await asyncio.to_thread(path.read_bytes)
        except OSError as exc:
            raise OpenFileError(f"文件打不开：{exc.strerror or exc}") from exc
        meta, _total = await _create_doc(hub, body, path.name, folder)
        return meta
    if suffix == ".wbz":
        own = hub.store.board_id_of(path)
        if own is not None:
            # 回收站里那块：打开它就是要用它，先恢复
            await hub.restore_board(own)
            if not await hub.select_board(own):
                await hub.broadcast_switch()
            return hub.core.board_meta(own) or {}
        try:
            meta = await hub.import_board_file(path)
        except ValueError as exc:  # BoardFileError
            log.warning("导入白板文件失败：%s", exc)
            raise OpenFileError(str(exc)) from exc
        opened = await _file_and_switch(hub, meta, folder)
        runtime = await hub.core.load(meta["id"])
        missing = hub.store.pictures.missing(runtime.strokes.values()) if runtime is not None else 0
        if missing:
            log.warning("server.open_local_file：%s 用到的图片有 %d 张找不到", path, missing)
        return {**opened, "missing_pictures": missing}
    raise OpenFileError(f"不支持的文件类型：{suffix or '无扩展名'}")


async def handle_doc_text_sizes(request: web.Request) -> web.Response:
    """``GET /api/doc/<id>/text-sizes``：文档板每一页正文的字号和右边缘，新文字框照它们定字号、换行。

    回复 ``{"sizes": [每页的字号或 null], "rights": [正文写到离页面左边多远，或 null]}``，顺序是白板上的页
    （空白页是 null）。原件不会变，算一次记在内存里。量不出来不是错：那一页回 null，前端按缩放定字号、写到页边。"""
    from .. import docs

    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    if board_id != hub.current_id:
        require(request, "manage")
    meta = hub.store.get_meta(board_id)
    doc = models.doc_of(meta) if meta else None
    if doc is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    src = doc.get("src") or list(range(len(doc["pages"])))
    cache = request.app[TEXT_SIZE_KEY]
    key = (board_id, str(path), path.stat().st_mtime, tuple(src))
    if key not in cache:
        try:
            async with request.app[RENDER_KEY].of(path):
                cache[key] = await asyncio.to_thread(docs.page_texts, path, src)
        except Exception:  # noqa: BLE001 - 量不出来不影响写字：每页都按 null 回
            log.exception("server.handle_doc_text_sizes：白板 %s 量正文字号失败", board_id)
            cache[key] = [docs.PageText()] * len(src)
    pages = cache[key]
    return web.json_response({"sizes": [page.size for page in pages], "rights": [page.right for page in pages]})


async def handle_doc_text_lines(request: web.Request) -> web.Response:
    """``GET /api/doc/<id>/<原件的页>/text``：这一页上的字和答题横线在哪里，新文字框照点的地方旁边的字定字号、坐在线上。

    回复 ``{"lines": [[左, 右, 基线, 字号], ...], "rules": [[左, 右, y, y, ...], ...]}``（docs.page_marks），单位和 ``text-sizes`` 一样，从页面左上角量。一页一页地要：
    几百页的文档一次全给有几 MB，量完要十几秒。一页几十毫秒，页面自己记着，这里不缓存。"""
    from .. import docs

    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    if board_id != hub.current_id:
        require(request, "manage")
    meta = hub.store.get_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    try:
        index = int(request.match_info["index"])
    except ValueError as exc:
        raise web.HTTPBadRequest(text="页码不对") from exc
    try:
        async with request.app[RENDER_KEY].of(path, index):
            marks = await asyncio.to_thread(docs.page_marks, path, index)
    except Exception:  # noqa: BLE001 - 读不出来不影响写字：照整页的字号，不对齐横线
        log.exception("server.handle_doc_text_lines：白板 %s 第 %s 页读字的位置失败", board_id, index + 1)
        marks = {"lines": [], "rules": []}
    return web.json_response(marks)


def _original_of(request: web.Request) -> Tuple[str, Path]:
    """请求要的那块文档板的编号和原件。

    只能写字的设备只看得到正在用的那块白板的页面；别的文档板要「管理白板」权限。
    """
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    if board_id != hub.current_id:
        require(request, "manage")
    meta = hub.store.get_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    return board_id, path


async def handle_doc_original(request: web.Request) -> web.StreamResponse:
    """``GET /api/doc/<id>/original``：原件本身。iPad App 存一份，Mac 不在时自己画页（docs/ipad-shell.md 第 13 节）。"""
    _board_id, path = _original_of(request)
    headers = {"Content-Type": "application/octet-stream", "X-Content-Type-Options": "nosniff"}
    return web.FileResponse(path, headers=headers)


async def handle_doc_page(request: web.Request) -> web.StreamResponse:
    """渲染文档板的某一页。原件不会变，画法变了地址里的版本也变（models.DOC_RENDER），所以可以长期缓存。"""
    from .. import docs

    board_id, path = _original_of(request)
    try:
        index = int(request.match_info["index"])
        width = int(request.query.get("w", "1200"))
    except ValueError:
        raise web.HTTPBadRequest()

    width = max(docs.MIN_RENDER_WIDTH, min(docs.MAX_RENDER_WIDTH, width))
    etag = f'"{board_id}-{index}-{width}-{models.DOC_RENDER}"'
    if request.headers.get("If-None-Match") == etag:
        return web.Response(status=304, headers={"ETag": etag})

    try:
        async with request.app[RENDER_KEY].of(path, index):
            body, content_type = await asyncio.to_thread(docs.cached_page, path, index, width)
    except docs.DocError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("渲染文档页失败")
        raise web.HTTPInternalServerError(text="渲染失败") from exc
    return web.Response(
        body=body,
        content_type=content_type,
        headers={"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable"},
    )


async def doc_thumb(app: web.Application, board_id: str):
    """文档板没有上传过缩略图时，直接拿原件首页当封面。"""
    from .. import docs

    hub: Hub = app[HUB_KEY]
    meta = hub.store.get_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        return None
    path = hub.store.doc_path(board_id)
    if path is None:
        return None
    try:
        async with app[RENDER_KEY].of(path, 0):
            return await asyncio.to_thread(docs.render_page, path, 0, 420)
    except Exception as exc:  # noqa: BLE001 - 封面画不出来不影响选板
        log.warning("文档板封面渲染失败 %s：%s", board_id, exc)
        return None


async def stop_reading(app: web.Application) -> None:
    docproc.close(app[READING_KEY])


def setup(app: web.Application) -> None:
    app[READING_KEY] = docproc.reopen()  # 换存储目录时服务端在同一个进程里重开，上一次停下时关掉了
    app.on_shutdown.append(stop_reading)
    app[RENDER_KEY] = RenderSlots()
    app[TEXT_SIZE_KEY] = {}
    app.router.add_post("/api/doc", handle_doc_upload)
    app.router.add_post("/api/board/{board_id}/pages", handle_doc_pages_change)
    app.router.add_post("/api/doc/stage", handle_doc_stage)
    app.router.add_get("/api/doc/stage/{stage_id}/{index}", handle_doc_stage_page)
    app.router.add_post("/api/doc/stage/{stage_id}", handle_doc_stage_create)
    app.router.add_delete("/api/doc/stage/{stage_id}", handle_doc_stage_drop)
    # 顺序不能换：{index} 那条也匹配得上 original 和 text-sizes
    app.router.add_get("/api/doc/{board_id}/original", handle_doc_original)
    app.router.add_get("/api/doc/{board_id}/text-sizes", handle_doc_text_sizes)
    app.router.add_get("/api/doc/{board_id}/{index}", handle_doc_page)
    app.router.add_get("/api/doc/{board_id}/{index}/text", handle_doc_text_lines)
