"""贴在白板上的图片：上传，和给屏幕用的缩小版。文件怎么存在 ``whiteboard/picturefiles.py``。"""

from __future__ import annotations

import asyncio

from aiohttp import web

from .. import picturefiles
from ..docworker import DocError
from ..hub import Hub
from .access import require_connected
from .common import HUB_KEY, log, read_body

# 同时处理几张：解一张几千万像素的照片要几百 MB 内存，不和正在看的文档抢
WORKING = 2
SLOTS_KEY: "web.AppKey[asyncio.Semaphore]" = web.AppKey("picture_slots", asyncio.Semaphore)


async def handle_picture_upload(request: web.Request) -> web.Response:
    """``POST /api/pictures?client=…&src=…``：请求体就是图片文件，答复 ``{src, width, height}``。

    打开着白板的设备都能传：能写字就能贴图。同一张再传一次没有影响，断线重连后页面照样补传。
    422 是这张图用不了，不用再传；400 是没传完整，再传一次。存好之后告诉所有连着的页面，先收到内容、还在画灰框的马上换上。
    """
    require_connected(request)
    hub: Hub = request.app[HUB_KEY]
    body = await read_body(request, picturefiles.MAX_BYTES)
    try:
        async with request.app[SLOTS_KEY]:
            done = await asyncio.to_thread(hub.store.pictures.add, body, request.query.get("src", ""))
    except picturefiles.Incomplete as exc:
        log.warning("server.handle_picture_upload：%s（%d 字节），等页面再传", exc, len(body))
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except DocError as exc:
        log.warning("server.handle_picture_upload：不收这张图片（%d 字节）：%s", len(body), exc)
        raise web.HTTPUnprocessableEntity(text=str(exc)) from exc
    except OSError as exc:
        log.error("server.handle_picture_upload：图片存不下：%s", exc)
        raise web.HTTPInsufficientStorage(text="无法保存图片") from exc
    for conn in list(hub.core.connections()):
        await conn.send({"t": "picture", "src": done["src"]})
    return web.json_response(done)


async def handle_picture(request: web.Request) -> web.Response:
    """``GET /api/pictures/<名字>?w=<长边像素>``：给屏幕用的一份，已经转正，动图只有第一帧。

    不另外要权限：名字是内容的摘要，猜不出来，看过那块白板的设备才知道。内容不会变，可以一直缓存。
    """
    hub: Hub = request.app[HUB_KEY]
    src = request.match_info["src"]
    try:
        longest = int(request.query.get("w", str(picturefiles.MAX_VIEW)))
    except ValueError as exc:
        raise web.HTTPBadRequest(text="w 必须是整数") from exc
    try:
        async with request.app[SLOTS_KEY]:
            body, content_type = await asyncio.to_thread(hub.store.pictures.view, src, longest)
    except FileNotFoundError as exc:  # 忽略：还没传到是正常的，页面过一会儿再来
        raise web.HTTPNotFound(text="还没有这张图片", headers={"Cache-Control": "no-store"}) from exc
    except DocError as exc:
        log.warning("server.handle_picture：图片 %s 画不出来：%s", src, exc)
        raise web.HTTPUnprocessableEntity(text=str(exc), headers={"Cache-Control": "no-store"}) from exc
    headers = {"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}
    return web.Response(body=body, content_type=content_type, headers=headers)


def setup(app: web.Application) -> None:
    app[SLOTS_KEY] = asyncio.Semaphore(WORKING)
    app.router.add_post("/api/pictures", handle_picture_upload)
    app.router.add_get("/api/pictures/{src}", handle_picture)
