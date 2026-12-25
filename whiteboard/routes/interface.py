"""现在用哪一份界面：平时是应用自带的，装过界面包就是包里的（webbundle.py），和新界面的看守（webwatch.py）。"""

from __future__ import annotations

from typing import Optional

from aiohttp import web

from ..webbundle import APP_WEB, SDK_WEB, WebFiles
from ..webwatch import Watch
from .access import authenticate

WEB_KEY: "web.AppKey[WebFiles]" = web.AppKey("web_files")
WATCH_KEY: "web.AppKey[Watch]" = web.AppKey("web_watch")


def static_file(request: web.Request) -> Optional[web.FileResponse]:
    """``/static/…`` 在界面包里的那份；用着应用自带的界面时返回 None。"""
    if request.method not in ("GET", "HEAD"):
        return None
    found = _find(request.app[WEB_KEY], APP_WEB, request.path.lstrip("/"))
    return web.FileResponse(found) if found else None


def sdk_file(files: WebFiles):
    """给 ``inksync.serve_sdk``：``/inksync/…`` 在界面包里的那份。"""
    return lambda tail: _find(files, SDK_WEB, tail)


def _find(files: WebFiles, place: str, tail: str):
    try:
        return files.find(place, tail)
    except FileNotFoundError as exc:
        raise web.HTTPNotFound() from exc


def page_kind(request: web.Request, role: str) -> str:
    """看守把页面分成两种：Mac 上的，和 iPad 上的。iPad 的 Safari 默认报桌面版的名字，从别的机器来的 Safari 都算它。"""
    agent = request.headers.get("User-Agent", "")
    safari = "Safari/" in agent and "Chrome" not in agent and "Android" not in agent
    return "ipad" if role == "ipad" or (safari and not authenticate(request).local) else "mac"


async def handle_watch(request: web.Request) -> web.Response:
    try:
        report = await request.json()
    except (ValueError, TypeError) as exc:
        raise web.HTTPBadRequest() from exc
    if not isinstance(report, dict):
        raise web.HTTPBadRequest()
    return web.json_response({"next": await request.app[WATCH_KEY].heard(report)})


def setup(app: web.Application) -> None:
    app.router.add_post("/api/web/watch", handle_watch)
