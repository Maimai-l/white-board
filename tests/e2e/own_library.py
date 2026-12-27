"""iPad 自己的白板库，接在现有的测试下面：``WB_E2E_OWN=1`` 时，白板由 kernel/src/host.rs 管，不由 Mac 的服务端管。

页面、图标这些文件还是服务端给；``/ws`` 和 HOSTED 里的地址改由内核回答。用例照旧像人一样操作页面，
看不出背后换了一个。要先编译内核（kernel/README.zh-CN.md）。
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

from aiohttp import WSMsgType, web
from inksync import server as inksync_server

from whiteboard import __version__

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kernel" / "python"))

HOSTED = re.compile(r"/api/(boards|apps|thumb/[^/]+|board/[^/]+/pages)")
SAVE_EVERY = 0.5


class OwnLibrary:
    def __init__(self, root: Path):
        import whiteboard_kernel  # 只有这样跑时才要编译好的内核

        root.mkdir(parents=True, exist_ok=True)
        about = {"server": inksync_server.server_field(), "info": {"version": __version__, "port": 0}}
        self.host = whiteboard_kernel.Host(root, about)
        self.sockets = {}
        self.sending = asyncio.Lock()

    async def send(self):
        async with self.sending:  # 每条连接收到的先后和内核给的一样
            for conn, words in self.host.outgoing():
                ws = self.sockets.get(conn)
                if ws is None or ws.closed:
                    continue
                try:
                    await (ws.close() if words is None else ws.send_str(words))
                except ConnectionResetError:
                    pass  # 忽略：页面已经关了，收不到

    async def talk(self, request):
        ws = web.WebSocketResponse(max_msg_size=0)
        await ws.prepare(request)
        conn = self.host.connect()
        self.sockets[conn] = ws
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    self.host.receive(conn, msg.data)
                    await self.send()
        finally:
            del self.sockets[conn]
            self.host.gone(conn)
            await self.send()
        return ws

    @web.middleware
    async def answer(self, request, handler):
        if request.path == "/ws":
            return await self.talk(request)
        if not HOSTED.fullmatch(request.path):
            return await handler(request)
        status, kind, body = self.host.request(request.method, request.path, await request.read())
        await self.send()
        return web.Response(status=status, content_type=kind, body=body, headers={"Cache-Control": "no-cache"})

    async def keep(self, _app):
        async def save():
            while True:
                await asyncio.sleep(SAVE_EVERY)
                await asyncio.to_thread(self.host.flush)
                await self.send()

        saving = asyncio.create_task(save())
        yield
        saving.cancel()
        await asyncio.gather(saving, return_exceptions=True)
        for ws in list(self.sockets.values()):
            await ws.close()
        self.host.flush()
        self.host.close()


def install():
    """之后起的服务端，白板都归内核管。"""
    from whiteboard import runner, server

    def create_app(config, store=None):
        app = server.create_app(config, store)
        library = OwnLibrary(Path(config.data_dir) / "own")
        app.middlewares.insert(1, library.answer)  # 排在挡别的网站的那一个后面
        app.cleanup_ctx.append(library.keep)
        return app

    runner.create_app = create_app
