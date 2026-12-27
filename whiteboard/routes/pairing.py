"""配对的接口（docs/backlog/032 的「配对」）。

iPad 用的两个不要权限：请 Mac 显示二维码，用码换密钥。别的只给这台 Mac 和配对过的那台设备自己。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict

from aiohttp import web

from .. import __version__, netinfo
from ..pairing import PROTOCOL, NotPaired, is_device_id
from .access import PAIRING_KEY, refresh_permissions, require_local, require_paired
from .common import HUB_KEY, log, read_body

SHOWN_WITHIN = 1.5  # 弹面板的消息发出去之后，等 Mac 的页面这么久


async def _json(request: web.Request) -> Dict[str, Any]:
    try:
        raw = json.loads(await read_body(request, 4096) or b"{}")
    except ValueError as exc:
        raise web.HTTPBadRequest(text="请求不是 JSON") from exc
    if not isinstance(raw, dict):
        raise web.HTTPBadRequest(text="请求不是对象")
    return raw


async def _about(request: web.Request) -> Dict[str, Any]:
    hub = request.app[HUB_KEY]
    return {
        "name": await asyncio.to_thread(netinfo.computer_name),
        "library": hub.shared.id(),
        "protocol": PROTOCOL,
        "version": __version__,
    }


async def _tell(request: web.Request, **said: Any) -> None:
    """告诉这台 Mac 上开着的页面。"""
    pairing = request.app[PAIRING_KEY]
    await request.app[HUB_KEY].tell_mac({"t": "pairing", "paired": pairing.listing(), **said})


async def handle_ask(request: web.Request) -> web.Response:
    """iPad 上点了「配对」：请这台 Mac 打开连接面板。``shown`` 是面板真的开着。"""
    name = (await _json(request)).get("name")
    pairing = request.app[PAIRING_KEY]
    if not pairing.showing and pairing.may_ask():
        await _tell(request, asked=name if isinstance(name, str) and name else "iPad")
        loop = asyncio.get_running_loop()
        until = loop.time() + SHOWN_WITHIN
        while not pairing.showing and loop.time() < until:
            await asyncio.sleep(0.05)
    return web.json_response({**await _about(request), "shown": pairing.showing})


async def handle_claim(request: web.Request) -> web.Response:
    body = await _json(request)
    device, given = body.get("device"), body.get("code")
    if not is_device_id(device) or not isinstance(given, str):
        raise web.HTTPBadRequest(text="缺配对码")
    if body.get("protocol") != PROTOCOL:
        # 两边同步的办法合不上：iPad 按谁的版本小说明要更新哪一边。码留着，更新完还能用
        return web.json_response({"reason": "version", **await _about(request)}, status=409)
    pairing = request.app[PAIRING_KEY]
    try:
        paired, key = pairing.claim(given, device, body.get("name") or "")
    except NotPaired as exc:
        log.warning("pairing.handle_claim：%s 没有配成：%s", request.remote, exc.reason)
        if exc.reason == "over":
            await _tell(request, over=True)
        return web.json_response({"reason": exc.reason}, status=403)
    except OSError as exc:
        log.error("pairing.handle_claim：存不下：%s", exc)
        return web.json_response({"reason": "disk"}, status=507)
    await _tell(request, done={"id": paired["id"], "name": paired["name"]})
    return web.json_response({**await _about(request), "key": key})


async def handle_leave(request: web.Request) -> web.Response:
    """iPad 上移除了这台 Mac。"""
    request.app[PAIRING_KEY].remove(require_paired(request))
    await _changed(request)
    return web.json_response({"ok": True})


async def _changed(request: web.Request) -> None:
    await refresh_permissions(request.app)
    await _tell(request)


async def handle_open(request: web.Request) -> web.Response:
    require_local(request)
    return web.json_response(request.app[PAIRING_KEY].open())


async def handle_close(request: web.Request) -> web.Response:
    require_local(request)
    request.app[PAIRING_KEY].close(request.match_info["code_id"])
    return web.json_response({"ok": True})


async def handle_devices(request: web.Request) -> web.Response:
    require_local(request)
    return web.json_response({"paired": request.app[PAIRING_KEY].listing()})


async def handle_rename(request: web.Request) -> web.Response:
    require_local(request)
    name = (await _json(request)).get("name")
    if not isinstance(name, str) or not request.app[PAIRING_KEY].rename(request.match_info["device"], name):
        raise web.HTTPNotFound(text="没有这台设备")
    await _tell(request)
    return web.json_response({"ok": True})


async def handle_remove(request: web.Request) -> web.Response:
    require_local(request)
    request.app[PAIRING_KEY].remove(request.match_info["device"])
    await _changed(request)
    return web.json_response({"ok": True})


def setup(app: web.Application) -> None:
    app.router.add_post("/api/pair/ask", handle_ask)
    app.router.add_post("/api/pair", handle_claim)
    app.router.add_post("/api/pair/leave", handle_leave)
    app.router.add_post("/api/pair/code", handle_open)
    app.router.add_delete("/api/pair/code/{code_id}", handle_close)
    app.router.add_get("/api/pair/devices", handle_devices)
    app.router.add_post("/api/pair/devices/{device}", handle_rename)
    app.router.add_delete("/api/pair/devices/{device}", handle_remove)
