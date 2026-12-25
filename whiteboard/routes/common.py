"""几个路由模块共用的：app 上的键、日志、页面文件的位置、读请求体。不引用别的路由模块。"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiohttp import web
from inksync import Spaces

from .. import resources
from ..config import Config
from ..hub import Hub

# 拆分之前都在 whiteboard/server.py 里：日志里的名字不变，查日志的办法就不用变
log = logging.getLogger("whiteboard.server")

WEB_DIR = resources.web_dir()

# aiohttp 的类型安全键，避免字符串键的命名冲突。这三个由 server.create_app 放进 app；
# 只有一个模块用的键和那个模块放在一起
CONFIG_KEY: "web.AppKey[Config]" = web.AppKey("config")
HUB_KEY: "web.AppKey[Hub]" = web.AppKey("hub")
SPACES_KEY: "web.AppKey[Spaces]" = web.AppKey("spaces")


async def read_body(request: web.Request, limit: int, stalled: Optional[float] = None) -> bytes:
    """按块读完请求体。``StreamReader.read(n)`` 只保证「至多 n 字节」，
    大文件必须自己循环，否则会读成半截。``stalled`` 秒一点都没来就回 408。"""
    chunks = []
    total = 0
    while True:
        try:
            chunk = await asyncio.wait_for(request.content.read(64 * 1024), stalled)
        except asyncio.TimeoutError as exc:
            log.warning("server.read_body：%s 传到 %d 字节就停了", request.path, total)
            raise web.HTTPRequestTimeout(text="没有传完整") from exc
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=total)
        chunks.append(chunk)
    return b"".join(chunks)
