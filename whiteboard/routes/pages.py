"""白板页面：首页、描述文件、图标，以及页面上白板库要的列表和缩略图。"""

from __future__ import annotations

import re
from typing import Optional

from aiohttp import web

from .. import netinfo, profile
from ..config import Config
from ..hub import Hub
from .access import granted, require
from .apps import list_apps
from .common import CONFIG_KEY, HUB_KEY, WEB_DIR, read_body
from .diagnostics import running_build
from .docs import doc_thumb

MAX_THUMB_BYTES = 512 * 1024
HOST_RE = re.compile(r"[\w.:%\[\]-]{1,255}")  # 主机名或 IP 地址（IPv6 带方括号）


def detect_role(user_agent: str, override: Optional[str] = None) -> str:
    """区分访问设备：Mac 端拿到完整 GUI，iPad 端只有书写界面。"""
    if override in ("mac", "ipad"):
        return override
    ua = (user_agent or "").lower()
    if "ipad" in ua or "iphone" in ua or "ipod" in ua:
        return "ipad"
    return "mac"


async def handle_index(request: web.Request) -> web.Response:
    role = detect_role(request.headers.get("User-Agent", ""), request.query.get("role"))
    # Mac 上设了「iPad 首页」时，iPad（外壳或主屏图标）打开就进入那个应用。
    # 带 ?home=… 的地址不跳转，应用靠它回到白板。
    config: Config = request.app[CONFIG_KEY]
    home = config.ipad_home
    if role == "ipad" and home and "home" not in request.query and home in list_apps(config):
        raise web.HTTPFound(f"/apps/{home}/")
    # 界面按这份清单决定露出哪些管理入口；真正的拦截在服务端，这里只是别画出来。
    html = (WEB_DIR / "index.html").read_text("utf-8")
    html = html.replace("{{ROLE}}", role)
    html = html.replace("{{PERMS}}", " ".join(sorted(granted(request))))
    # 每个客户端都要拿得到，所以写在页面上而不是放进 /api/info——那个要 manage 权限，
    # iPad 通常没有
    html = html.replace("{{BUILD}}", running_build())
    return web.Response(
        text=html,
        content_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


async def handle_profile(request: web.Request) -> web.Response:
    config: Config = request.app[CONFIG_KEY]
    host = request.query.get("host")
    if host and not HOST_RE.fullmatch(host):
        raise web.HTTPBadRequest(text="host 不是主机名或 IP 地址")
    host = host or netinfo.local_hostname()
    url = f"http://{host}:{config.port}/"
    return web.Response(
        body=profile.build_profile(url),
        content_type="application/x-apple-aspen-config",
        headers={
            "Content-Disposition": 'attachment; filename="whiteboard.mobileconfig"',
            "Cache-Control": "no-store",
        },
    )


async def handle_icon(request: web.Request) -> web.Response:
    return web.Response(body=profile.icon_png(180), content_type="image/png")


async def handle_boards(request: web.Request) -> web.Response:
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    payload = hub.boards_payload()
    return web.json_response({**payload, "current": hub.current_id})


_BLANK_THUMB = profile._png(3, 2, [bytearray(b"\xff" * 12) for _ in range(2)])


async def handle_thumb_get(request: web.Request) -> web.StreamResponse:
    require(request, "manage")  # 缩略图只有白板选择界面在用
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    path = hub.store.thumb_path(board_id)
    if not path.exists():
        thumb = await doc_thumb(request.app, board_id)
        if thumb is not None:
            body, content_type = thumb
            return web.Response(body=body, content_type=content_type, headers={"Cache-Control": "no-cache"})
        # 还没生成缩略图的白板返回一张空白图，界面上就是一块空白板。
        return web.Response(body=_BLANK_THUMB, content_type="image/png", headers={"Cache-Control": "no-store"})
    return web.FileResponse(path, headers={"Cache-Control": "no-cache"})


async def handle_thumb_post(request: web.Request) -> web.Response:
    """Mac 端在切换 / 关闭白板时上传缩略图，用于无文字的白板选择界面。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    if not hub.core.exists(board_id):
        raise web.HTTPNotFound()
    if hub.core.is_transient(board_id):
        return web.json_response({"ok": True, "skipped": True})  # 速写板不存任何东西
    body = await read_body(request, MAX_THUMB_BYTES)
    try:
        hub.store.save_thumb(board_id, body)
    except (ValueError, OSError) as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response({"ok": True})


def setup(app: web.Application) -> None:
    app.router.add_get("/", handle_index)
    app.router.add_get("/profile.mobileconfig", handle_profile)
    app.router.add_get("/icon.png", handle_icon)
    app.router.add_get("/api/boards", handle_boards)
    app.router.add_get("/api/thumb/{board_id}", handle_thumb_get)
    app.router.add_post("/api/thumb/{board_id}", handle_thumb_post)
