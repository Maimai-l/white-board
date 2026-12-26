"""导出：文档板连同笔迹、按页导出成 PDF 或图片、下载白板文件。要「导出」权限。"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import urllib.parse
from pathlib import Path
from typing import Callable

from aiohttp import web

from inksync.storage import without_cids

from .. import models, picturepdf
from ..hub import Hub
from .access import require
from .common import HUB_KEY, log


async def handle_doc_export(request: web.Request) -> web.StreamResponse:
    """把笔迹合进原件导出；PDF 走矢量叠加，图片按原分辨率栅格化。

    带 ``?format=`` 时是分页导出（:func:`handle_page_export`），任何白板都可以。
    """
    from .. import docs

    require(request, "export")  # 导出能把任意一块白板整份取走
    if "format" in request.query:
        return await handle_page_export(request)
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    meta = hub.core.board_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")

    strokes = await _strokes(hub, board_id)
    name = docs.default_export_name(meta)
    if "src" in models.doc_of(meta):
        # 选过页或加过空白页的文档板：白板上的页和原件对不上，按白板上的页导出 PDF
        from .. import export as exporter

        try:
            result = await asyncio.to_thread(exporter.export, meta, strokes, exporter.Options(format="pdf"), path)
        except docs.DocError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        name = str(Path(name).with_suffix(".pdf"))
        quoted = urllib.parse.quote(name)
        log.info("导出文档板 %s：%d 笔，%.1f KB", board_id, len(strokes), len(result.body) / 1024)
        return web.Response(
            body=result.body,
            content_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}", "Cache-Control": "no-store"},
        )
    out_dir = Path(tempfile.mkdtemp(prefix="whiteboard-export-"))
    out = out_dir / name
    try:
        await asyncio.to_thread(docs.export, path, strokes, out)
        body = out.read_bytes()
    except docs.DocError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("导出文档失败")
        raise web.HTTPInternalServerError(text="导出失败") from exc
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)

    quoted = urllib.parse.quote(name)
    log.info("导出文档板 %s：%d 笔，%.1f KB", board_id, len(strokes), len(body) / 1024)
    return web.Response(
        body=body,
        content_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Cache-Control": "no-store",
        },
    )


async def _strokes(hub: Hub, board_id: str):
    """要导出的笔画，图片挂上了各自的文件。"""
    return picturepdf.attach(await hub.strokes_of(board_id), hub.store.pictures)


async def _export_source(request: web.Request):
    """导出要用的 ``(白板 id, 元数据, 笔画)``；白板不存在时 404。"""
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    meta = hub.core.board_meta(board_id)
    if not meta:
        raise web.HTTPNotFound()
    return board_id, meta, await _strokes(hub, board_id)


async def handle_export_pages(request: web.Request) -> web.Response:
    """``GET /api/export/{board}/pages?paper=a4``：自动分页的页框，给导出对话框预览用。"""
    from .. import pagination

    require(request, "export")
    board_id, meta, strokes = await _export_source(request)
    paper = request.query.get("paper") or pagination.DEFAULT_PAPER
    try:
        # 「跟随内容」没有统一的纸张：每页的纸在页框里
        size = None if pagination.is_content_paper(paper) else pagination.paper_size(paper)
        pages = await asyncio.to_thread(pagination.auto_pages, meta, strokes, paper)
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    # 「整块」导出的那一页；文档板导出的总是原件的页，没有整块
    whole = None if models.doc_of(meta) is not None else pagination.whole_page(meta, strokes)
    return web.json_response(
        {
            "board": board_id,
            "kind": models.kind_of(meta),
            "paper": [size[0], size[1]] if size else pagination.CONTENT_PAPER,
            "margin": pagination.MARGIN,
            "pages": pages,
            "whole": whole,
        },
        headers={"Cache-Control": "no-store"},
    )


async def handle_page_export(request: web.Request) -> web.StreamResponse:
    """分页导出：选中的页导出成 PDF、PNG 压缩包或单张 PNG（``whiteboard/export.py``）。

    POST 的请求体是 JSON（可以带自己调整过的页框）；GET 用查询参数，页框只能自动分
    或整块一页。``format=wbz`` 下载白板文件本身（:func:`_raw_board_file`）。
    """
    from .. import docs, export

    require(request, "export")
    try:
        if request.method == "POST":
            try:
                raw = await request.json(loads=models.parse_json)
            except ValueError as exc:
                raise export.ExportError("the request body must be JSON") from exc
            options = export.parse_options(raw)
        else:
            options = export.options_from_query(request.query)
    except export.ExportError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    if options.format == export.RAW_FORMAT:
        return await _raw_board_file(request)

    board_id, meta, strokes = await _export_source(request)
    hub: Hub = request.app[HUB_KEY]
    path = hub.store.doc_path(board_id) if models.doc_of(meta) is not None else None
    if models.doc_of(meta) is not None and path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    try:
        body, content_type, name, dpi = await asyncio.to_thread(export.export, meta, strokes, options, path)
    except export.ExportError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except docs.DocError as exc:
        log.warning("分页导出 %s 失败：%s", board_id, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("分页导出 %s 出错", board_id)
        raise web.HTTPInternalServerError(text="导出失败") from exc

    log.info("分页导出 %s：%s，%d 笔，%.1f KB", board_id, options.format, len(strokes), len(body) / 1024)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}",
        "Cache-Control": "no-store",
    }
    if dpi is not None:
        # PNG 实际的清晰度：超过单页像素上限时比要的低，界面可以据此提示
        headers["X-Export-Dpi"] = f"{dpi:g}"
    return web.Response(body=body, content_type=content_type, headers=headers)


async def _raw_board_file(request: web.Request) -> web.StreamResponse:
    """``format=wbz``：白板文件本身，给开发者复现问题用。

    先把内存里的改动存盘（``Hub.flush``，和自动保存、退出时走同一条路），再原样读文件，
    所以下载到的就是此刻的白板。读不全而锁住的白板不会被存盘覆盖，下载到的是磁盘上
    那份原文件。贴在上面的图片一起放进去。速写板不存盘，没有文件。文档板只有 ``.wbz``，原件不在里面：要在别处
    打开，得把原件放进旁边的 ``docs/``（见 README「从访达打开文件」）。
    """
    from .. import export

    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    meta = hub.core.board_meta(board_id)
    if not meta:
        raise web.HTTPNotFound()
    if hub.core.is_transient(board_id):
        raise web.HTTPNotFound(text="临时白板不存盘，没有白板文件")
    await hub.core.flush()
    path = hub.store.core.board_path(board_id)
    # 带很多图片的可以有几百 MB：写在临时文件里，再一段一段发，不放进内存
    with tempfile.TemporaryFile(prefix="whiteboard-export-") as packed:

        def pack() -> int:
            hub.store.pictures.pack(without_cids(path.read_bytes()), packed)
            return packed.tell()

        size = await _packed(board_id, path, pack)
        log.info("下载白板文件 %s：%.1f KB", board_id, size / 1024)
        response = web.StreamResponse(
            headers={
                "Content-Type": export.CONTENT_TYPES[export.RAW_FORMAT],
                "Content-Length": str(size),
                "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(export.raw_name(meta))}",
                "Cache-Control": "no-store",
            }
        )
        packed.seek(0)
        await response.prepare(request)
        while chunk := await asyncio.to_thread(packed.read, 1024 * 1024):
            await response.write(chunk)
        await response.write_eof()
        return response


async def _packed(board_id: str, path: Path, pack: Callable[[], int]) -> int:
    try:
        return await asyncio.to_thread(pack)
    except FileNotFoundError as exc:
        log.warning("server._raw_board_file：白板 %s 没有文件 %s", board_id, path)
        raise web.HTTPNotFound(text="白板文件不存在") from exc
    except OSError as exc:
        log.error("server._raw_board_file：读白板 %s 的文件失败：%s", board_id, exc)
        raise web.HTTPInternalServerError(text="白板文件读不出来") from exc


def setup(app: web.Application) -> None:
    app.router.add_get("/api/export/{board_id}", handle_doc_export)
    app.router.add_post("/api/export/{board_id}", handle_page_export)
    app.router.add_get("/api/export/{board_id}/pages", handle_export_pages)
