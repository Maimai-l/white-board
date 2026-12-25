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


def note_missing(request: web.Request) -> None:
    """页面要的文件没有。脚本少了不一定是路上丢的，看守要分得清（webwatch.py）。"""
    if request.path.startswith(("/static/", "/inksync/")) and request.path.endswith(".js"):
        request.app[WATCH_KEY].missing(request.remote or "")


def is_app_window(request: web.Request) -> bool:
    """是不是 Mac 应用自己的窗口：从本机来，地址是 page.py 的 ``page_url`` 给的。

    不看页面里有没有 pywebview 的接口：它什么时候到说不准，1.3.3 的窗口就因此把自己当成了浏览器。"""
    return request.query.get("window") == "inset" and authenticate(request).local


async def handle_watch(request: web.Request) -> web.Response:
    try:
        report = await request.json()
    except (ValueError, TypeError, RecursionError) as exc:  # 嵌套极深的是 RecursionError
        raise web.HTTPBadRequest() from exc
    if not isinstance(report, dict):
        raise web.HTTPBadRequest()
    return web.json_response({"next": await request.app[WATCH_KEY].heard(report)})


def setup(app: web.Application) -> None:
    app.router.add_post("/api/web/watch", handle_watch)
