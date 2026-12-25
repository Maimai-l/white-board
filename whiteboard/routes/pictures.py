"""贴在白板上的图片：上传，和给屏幕用的缩小版。文件怎么存在 ``whiteboard/picturefiles.py``。"""

from __future__ import annotations

import asyncio
import contextlib
import weakref
from typing import AsyncIterator, Dict

from aiohttp import web

from .. import docproc, picturefiles
from ..docworker import DocError
from ..hub import Hub
from .access import require_connected
from .common import HUB_KEY, log, read_body

# 给屏幕看的，同时处理几张：解一张几千万像素的照片要几百 MB 内存，不和正在看的文档抢
VIEWING = 2
# 同时收几张，和看的分开算：一台设备补传很多张时，别的设备照样看得到图
RECEIVING = 2
STALLED_SECONDS = 60.0  # 传到一半这么久没有动静就不等了，名额让给别人


class Turns:
    """上传排队：先轮到再读请求体，没轮到的不占内存。同一台设备的一张一张来。"""

    def __init__(self) -> None:
        self._slots = asyncio.Semaphore(RECEIVING)
        self._devices: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()

    @contextlib.asynccontextmanager
    async def mine(self, device: str) -> AsyncIterator[None]:
        lock = self._devices.setdefault(device, asyncio.Lock())
        async with lock, self._slots:
            yield


VIEWS_KEY: "web.AppKey[asyncio.Semaphore]" = web.AppKey("picture_views", asyncio.Semaphore)
TURNS_KEY: "web.AppKey[Turns]" = web.AppKey("picture_turns", Turns)


async def handle_picture_upload(request: web.Request) -> web.Response:
    """``POST /api/pictures?client=…&src=…``：请求体就是图片文件，答复 ``{src, width, height}``。

    打开着白板的设备都能传：能写字就能贴图。同一张再传一次没有影响，断线重连后页面照样补传。
    422 是这张图用不了，不用再传；别的都是这次没成，过一会儿再传。
    """
    conn = require_connected(request)
    hub: Hub = request.app[HUB_KEY]
    pictures = hub.store.pictures
    async with request.app[TURNS_KEY].mine(conn.id if conn is not None else ""):
        try:
            await asyncio.to_thread(pictures.make_room, request.content_length or 0)
            body = await read_body(request, picturefiles.MAX_BYTES, STALLED_SECONDS)
            done = await asyncio.to_thread(pictures.add, body, request.query.get("src", ""))
        except picturefiles.Incomplete as exc:
            log.warning("server.handle_picture_upload：%s（%d 字节），等页面再传", exc, len(body))
            raise web.HTTPBadRequest(text=str(exc)) from exc
        except docproc.WorkerGone as exc:
            if exc.why == "crash":
                raise _unusable(exc, len(body)) from exc
            # 忙不过来、内存不够、应用正要退出：不是图片的错，说 422 的话页面会扔掉它那一份
            log.warning("server.handle_picture_upload：这张图片没看成（%s），等页面再传", exc.why)
            raise web.HTTPServiceUnavailable(text="暂时无法处理图片") from exc
        except DocError as exc:
            raise _unusable(exc, len(body)) from exc
        except OSError as exc:
            log.error("server.handle_picture_upload：图片存不下：%s", exc)
            raise web.HTTPInsufficientStorage(text="无法保存图片") from exc
    await _tell(hub, done["src"])
    return web.json_response(done)


def _unusable(exc: DocError, size: int) -> web.HTTPUnprocessableEntity:
    log.warning("server.handle_picture_upload：不收这张图片（%d 字节）：%s", size, exc)
    return web.HTTPUnprocessableEntity(text=str(exc))


async def _tell(hub: Hub, src: str) -> None:
    """图片到了：正看着它的页面还画着灰框，马上换上。

    只告诉所看的白板上有这张图的：名字就是取图的钥匙（:func:`handle_picture`），看着别的白板的设备不能知道。
    文件先到、内容后到的不用说：页面收到内容时自己来取，已经在了。
    """
    for core in hub.open_cores():
        shows: Dict[str, bool] = {}
        for conn in core.connections():
            if conn.board not in shows:
                runtime = core.runtime(conn.board) if conn.board else None
                strokes = runtime.strokes.values() if runtime is not None else ()
                shows[conn.board] = any(stroke.get("src") == src for stroke in strokes)
            if shows[conn.board]:
                await conn.send({"t": "picture", "src": src})


async def handle_picture(request: web.Request) -> web.Response:
    """``GET /api/pictures/<名字>?w=<长边像素>``：给屏幕用的一份，已经转正，动图只有第一帧。

    不另外要权限，名字就是钥匙：它是内容的摘要，猜不出来，只跟着白板的内容、导出的白板文件和 :func:`_tell` 发给看得到
    那块白板的设备；日志里只留前 8 位（``recentlog``）。看过的设备以后还取得到，和它已经看过的内容一样收不回来。
    内容不会变，可以一直缓存。
    """
    hub: Hub = request.app[HUB_KEY]
    src = request.match_info["src"]
    try:
        longest = int(request.query.get("w", str(picturefiles.MAX_VIEW)))
    except ValueError as exc:
        raise web.HTTPBadRequest(text="w 必须是整数") from exc
    try:
        async with request.app[VIEWS_KEY]:
            body, content_type = await asyncio.to_thread(hub.store.pictures.view, src, longest)
    except FileNotFoundError as exc:  # 忽略：还没传到是正常的，页面过一会儿再来
        raise web.HTTPNotFound(text="还没有这张图片", headers={"Cache-Control": "no-store"}) from exc
    except DocError as exc:
        log.warning("server.handle_picture：图片 %s 画不出来：%s", src, exc)
        raise web.HTTPUnprocessableEntity(text=str(exc), headers={"Cache-Control": "no-store"}) from exc
    headers = {"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}
    return web.Response(body=body, content_type=content_type, headers=headers)


def setup(app: web.Application) -> None:
    app[VIEWS_KEY] = asyncio.Semaphore(VIEWING)
    app[TURNS_KEY] = Turns()
    app.router.add_post("/api/pictures", handle_picture_upload)
    app.router.add_get("/api/pictures/{src}", handle_picture)
