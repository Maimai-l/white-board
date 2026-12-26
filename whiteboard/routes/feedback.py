"""拷贝日志、提交反馈、登录 GitHub（docs/backlog/030-feedback-and-logs.md「给页面用的接口」）。

提交和取日志只给连着的设备（:func:`access.require_connected`），看没发出去的和登录只在这台 Mac 上。
"""

from __future__ import annotations

import asyncio
import json
import logging
import platform
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

from aiohttp import web
from aiohttp.http_exceptions import BadHttpMessage
from inksync import server as inksync_server
from inksync.hub import Conn

from .. import __version__, capture, feedback, ghsend, models, recentlog
from ..config import Config
from ..feedback import Feedback, Item, SaveError
from ..hub import Hub
from .access import require_connected, require_local
from .common import CONFIG_KEY, HUB_KEY

log = logging.getLogger(__name__)

FEEDBACK_KEY: "web.AppKey[Feedback]" = web.AppKey("feedback")
# 怎么截 Mac 窗口；测试里换成假的
CAPTURE_KEY: "web.AppKey[Callable[[], Optional[bytes]]]" = web.AppKey("capture")

MAX_META = 256 * 1024
MAX_AGE = 30 * 86400.0  # 离线时提交的，最多算到多久以前
PNG = b"\x89PNG\r\n\x1a\n"
KINDS = {"board": "白板", "note": "笔记", "doc": "文档"}
DEVICES = {"mac": "Mac", "ipad": "iPad", "browser": "浏览器"}
SAVE_STATUS = {"full": 507, "unwritable": 500, "too-many": 429}


def _error(status: int, reason: str) -> web.Response:
    return web.json_response({"error": reason}, status=status)


# ---------------------------------------------------------------- 随反馈一起记的几样


def _mac() -> str:
    """这台 Mac 的型号和系统，例如 ``Mac14,2，macOS 14.5``。"""
    if sys.platform != "darwin":
        return f"{platform.system()} {platform.release()}"
    try:
        model = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.model"], capture_output=True, text=True, timeout=5)
        name = model.stdout.strip() or "Mac"
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("feedback._mac：读不到型号：%s", exc)
        name = "Mac"
    return f"{name}，macOS {platform.mac_ver()[0]}"


async def _board(hub: Hub, board_id: str) -> str:
    """白板的概况：类型、页数、笔画和文字框的数量。不写名字和内容。"""
    runtime = await hub.core.load(board_id)
    if runtime is None:
        return "没有打开"
    parts = [KINDS[models.kind_of(runtime.meta)]]
    doc = models.doc_of(runtime.meta)
    if doc is not None:
        parts.append(f"{len(doc['pages'])} 页")
    texts = sum(1 for stroke in runtime.strokes.values() if stroke.get("tool") == "text")
    parts += [f"{len(runtime.strokes) - texts} 笔", f"{texts} 个文字框"]
    return "，".join(parts)


def _said(fields: Mapping[str, Any], name: str) -> str:
    """页面报来的一项，压成一行。"""
    value = fields.get(name)
    return recentlog.redact(" ".join(value.split())[:80]) if isinstance(value, str) else ""


async def _about(request: web.Request, conn: Optional[Conn], fields: Mapping[str, Any], at: float) -> List[str]:
    """拷贝的日志开头和 report.md 里的那几行。``fields`` 里认 ``model``、``os``、``shell``。"""
    hub: Hub = request.app[HUB_KEY]
    build = inksync_server.build_id()
    mac = await asyncio.to_thread(_mac)
    device = "，".join(part for part in (_said(fields, "model"), _said(fields, "os")) if part)
    role = _source(hub, conn)
    if not device and role == "mac":
        device = mac
    board = conn.board if conn is not None and conn.board else hub.follow_target()
    return [
        f"版本：{__version__}" + (f"（{build}）" if build != __version__ else ""),
        f"外壳构建号：{_said(fields, 'shell') or '无'}",
        f"设备：{DEVICES[role]}" + (f"，{device}" if device else ""),
        f"Mac：{mac}",
        f"白板：{await _board(hub, board)}",
        f"时间：{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(at))}",
    ]


def _source(hub: Hub, conn: Optional[Conn]) -> str:
    return hub.device_role(conn) if conn is not None else "mac"


# ---------------------------------------------------------------- 日志和截图


async def handle_log(request: web.Request) -> web.Response:
    conn = require_connected(request)
    now = request.app[FEEDBACK_KEY].clock.time()
    about = await _about(request, conn, request.query, now)
    lines = await asyncio.to_thread(recentlog.recent, now)
    text = "\n".join(about) + "\n\n" + (lines or "这段时间没有日志\n")
    return web.Response(text=text, headers={"Cache-Control": "no-store"})


async def handle_screen(request: web.Request) -> web.Response:
    """Mac 窗口现在的样子；截不到时 204。"""
    require_local(request)
    png = await asyncio.to_thread(request.app[CAPTURE_KEY])
    if not png:
        return web.Response(status=204)
    return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- 提交


async def _read_part(part: Any, limit: int) -> bytes:
    data = bytearray()
    while chunk := await part.read_chunk(256 * 1024):
        data += chunk
        if len(data) > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(data))
    return bytes(data)


async def _read_form(request: web.Request) -> "tuple[Dict[str, Any], bytes]":
    if request.content_type != "multipart/form-data":
        raise web.HTTPBadRequest(text="要 multipart/form-data")
    meta: Any = None
    screen = b""
    try:
        async for part in await request.multipart():
            if getattr(part, "name", None) == "meta":
                meta = models.parse_json(await _read_part(part, MAX_META))
            elif getattr(part, "name", None) == "screen":
                screen = await _read_part(part, feedback.MAX_SCREEN)
    except (ValueError, BadHttpMessage) as exc:  # BadHttpMessage：某一段的头不合格
        raise web.HTTPBadRequest(text="请求体读不出来") from exc
    if not isinstance(meta, dict):
        raise web.HTTPBadRequest(text="缺少 meta")
    if screen and not screen.startswith(PNG):
        raise web.HTTPBadRequest(text="截图必须是 PNG")
    return meta, screen


def _age(meta: Mapping[str, Any]) -> float:
    """提交到现在过了多久（秒）。两个时间都是那台设备自己的钟，相减就不怕它和 Mac 的钟对不上。"""
    times = [meta.get("submitted_at"), meta.get("sent_at")]
    if times == [None, None]:
        return 0.0
    if not all(map(models.is_number, times)):
        raise web.HTTPBadRequest(text="submitted_at 和 sent_at 要一起给，是毫秒数")
    return min(max(0.0, (times[1] - times[0]) / 1000), MAX_AGE)


async def handle_submit(request: web.Request) -> web.Response:
    conn = require_connected(request)
    box = request.app[FEEDBACK_KEY]
    meta, screen = await _read_form(request)
    id, text = meta.get("id"), meta.get("text")
    if not isinstance(id, str) or not feedback.ID_RE.match(id):
        raise web.HTTPBadRequest(text="id 不对")
    if not isinstance(text, str) or not text.strip() or len(text) > feedback.MAX_TEXT:
        raise web.HTTPBadRequest(text=f"text 必须是 1–{feedback.MAX_TEXT} 个字符")
    text = recentlog.redact(text.strip())
    now = box.clock.time()
    at = now - _age(meta)
    fields = meta.get("device") if isinstance(meta.get("device"), dict) else {}
    about = await _about(request, conn, fields, at)
    report = f"{text}\n\n---\n\n" + "".join(f"- {line}\n" for line in about)
    files = {ghsend.REPORT: report.encode("utf-8")}
    if meta.get("log", True) is not False:
        # 现在就取：过一会儿，那时候的日志可能已经被新的顶掉了
        lines = await asyncio.to_thread(recentlog.recent, at)
        files["log.txt"] = (lines or "这段时间没有日志\n").encode("utf-8")
    if screen:
        files["screen.png"] = screen
    item = feedback.new_item(id, text, _source(request.app[HUB_KEY], conn), at, now, sorted(files))
    try:
        state = await box.submit(item, files)
    except SaveError as exc:
        return _error(SAVE_STATUS[exc.reason], exc.reason)
    return web.json_response({"id": id, "state": state})


# ---------------------------------------------------------------- 状态和登录


async def handle_list(request: web.Request) -> web.Response:
    require_local(request)
    return web.json_response({"items": request.app[FEEDBACK_KEY].waiting()}, headers={"Cache-Control": "no-store"})


async def handle_state(request: web.Request) -> web.Response:
    require_connected(request)
    id = request.match_info["id"]
    state = request.app[FEEDBACK_KEY].state_of(id)
    if state is None:
        raise web.HTTPNotFound(text="没有这份反馈")
    return web.json_response({"id": id, "state": state}, headers={"Cache-Control": "no-store"})


async def handle_login(request: web.Request) -> web.Response:
    require_local(request)
    hub: Hub = request.app[HUB_KEY]

    async def done(ok: bool) -> None:
        await _send(hub, lambda local: {"t": "feedback-login", "ok": ok} if local else None)

    try:
        prompt = await request.app[FEEDBACK_KEY].login(done)
    except ghsend.LoginError as exc:
        log.warning("feedback.handle_login：%s", exc)
        return _error(503, exc.reason)
    return web.json_response(prompt, headers={"Cache-Control": "no-store"})


async def _send(hub: Hub, message: Callable[[bool], Optional[Dict[str, Any]]]) -> None:
    """发给打开着白板的页面。``message(是不是这台 Mac)`` 给出内容，None 是不发。"""
    for conn in hub.followers():
        if conn.legacy or conn.principal is None:
            continue
        content = message(conn.principal.local)
        if content is not None:
            await conn.send(content)


def _teller(hub: Hub) -> feedback.Notify:
    async def tell(item: Item, state: str) -> None:
        # 写了什么只给这台 Mac 看；别的设备只收编号，自己认是不是它交的
        full = {"t": "feedback", **feedback.describe(item, state)}
        await _send(hub, lambda local: full if local else {"t": "feedback", "id": item.id, "state": state})

    return tell


def setup(app: web.Application) -> None:
    config: Config = app[CONFIG_KEY]
    box = Feedback(config.path.parent / "feedback", ghsend.GitHub())
    box.notify = _teller(app[HUB_KEY])
    app[FEEDBACK_KEY] = box
    app[CAPTURE_KEY] = capture.window_png

    async def start(_app: web.Application) -> None:
        try:
            await box.start()
        except OSError:
            log.exception("feedback.setup：读不了上次没发出去的反馈")  # 白板照常打开

    async def stop(_app: web.Application) -> None:
        await box.stop()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
    app.router.add_get("/api/feedback", handle_list)
    app.router.add_post("/api/feedback", handle_submit)
    app.router.add_get("/api/feedback/log", handle_log)
    app.router.add_post("/api/feedback/screen", handle_screen)
    app.router.add_post("/api/feedback/login", handle_login)
    app.router.add_get("/api/feedback/{id}", handle_state)
