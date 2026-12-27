"""配对的 iPad 同步用的接口。合并的规则和每个请求的意思见 ``peersync.py`` 和 kernel/src/peer.rs。"""

from __future__ import annotations

import asyncio
import json
from typing import Tuple

from aiohttp import web

from .. import models, peersync
from ..pairing import PROTOCOL
from .access import PAIRING_KEY, require_paired
from .common import HUB_KEY, log, read_body
from .docs import MAX_DOC_BYTES

MAX_BATCH = 256 * 1024 * 1024


def _refuse(request: web.Request, exc: peersync.Refused) -> web.Response:
    log.warning("sync：%s %s 不做（%d）：%s", request.method, request.path, exc.status, exc)
    return web.json_response({"error": str(exc), "missing": list(exc.missing)}, status=exc.status)


def _without(request: web.Request) -> Tuple[str, ...]:
    """这几个文件 iPad 也没有：缺着照样收。"""
    return tuple(filter(None, request.query.get("without", "").split(",")))


def _framed(head: dict, body: bytes) -> web.Response:
    """头一行是 JSON，后面是文件内容。"""
    return web.Response(body=json.dumps(head).encode() + b"\n" + body, content_type="application/octet-stream")


async def handle_sync_list(request: web.Request) -> web.Response:
    request.app[PAIRING_KEY].synced(require_paired(request))
    return web.json_response({"protocol": PROTOCOL, **peersync.listing(request.app[HUB_KEY])})


async def handle_sync_get(request: web.Request) -> web.Response:
    require_paired(request)
    try:
        return _framed(*await peersync.fetch(request.app[HUB_KEY], request.match_info["board_id"]))
    except peersync.Refused as exc:
        return _refuse(request, exc)


async def handle_sync_apply(request: web.Request) -> web.Response:
    require_paired(request)
    body = await read_body(request, MAX_BATCH)
    try:
        asked = models.parse_json(body.decode("utf-8"))
        if not isinstance(asked, dict):
            raise ValueError("不是对象")
    except ValueError as exc:
        raise web.HTTPBadRequest(text="请求不是 JSON") from exc
    try:
        return web.json_response(
            await peersync.apply(request.app[HUB_KEY], request.match_info["board_id"], asked, _without(request))
        )
    except peersync.Refused as exc:
        return _refuse(request, exc)


async def handle_sync_create(request: web.Request) -> web.Response:
    require_paired(request)
    body = await read_body(request, MAX_BATCH)
    try:
        return web.json_response(
            await peersync.create(request.app[HUB_KEY], request.match_info["board_id"], body, _without(request))
        )
    except peersync.Refused as exc:
        return _refuse(request, exc)


async def handle_sync_file_get(request: web.Request) -> web.Response:
    require_paired(request)
    path = peersync.file_path(request.app[HUB_KEY], request.match_info["name"])
    if path is None:
        raise web.HTTPNotFound(text="没有这个文件")
    data = await asyncio.to_thread(path.read_bytes)
    return _framed({"ext": path.suffix.lower(), "size": len(data)}, data)


async def handle_sync_file_put(request: web.Request) -> web.Response:
    require_paired(request)
    body = await read_body(request, MAX_DOC_BYTES)
    name, suffix = request.match_info["name"], request.query.get("ext", "")
    try:
        await asyncio.to_thread(peersync.take_file, request.app[HUB_KEY], name, suffix, body)
    except peersync.Refused as exc:
        return _refuse(request, exc)
    except OSError as exc:
        log.error("sync.handle_sync_file_put：%s 存不下：%s", name, exc)
        return _refuse(request, peersync.Refused(507, "存不下"))
    return web.json_response({"ok": True})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/sync", handle_sync_list)
    app.router.add_get("/api/sync/file/{name}", handle_sync_file_get)
    app.router.add_put("/api/sync/file/{name}", handle_sync_file_put)
    app.router.add_get("/api/sync/{board_id}", handle_sync_get)
    app.router.add_post("/api/sync/{board_id}", handle_sync_apply)
    app.router.add_put("/api/sync/{board_id}", handle_sync_create)
