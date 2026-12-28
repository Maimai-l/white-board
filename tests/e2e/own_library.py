"""iPad 自己的白板库，接在现有的测试下面：``WB_E2E_OWN=1`` 时，白板由 kernel/src/host.rs 管，不由 Mac 的服务端管。

页面、图标这些文件还是服务端给；``/ws`` 和 HOSTED 里的地址改由内核回答。用例照旧像人一样操作页面，
看不出背后换了一个。要先编译内核（kernel/README.zh-CN.md）。
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web
from inksync import server as inksync_server

from e2e import own_export
from whiteboard import __version__, docs, store
from whiteboard.docworker import DocError
from whiteboard.picturefiles import Incomplete, PictureFiles

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kernel" / "python"))

HOSTED = re.compile(r"/api/(boards|apps|thumb/[^/]+|board/[^/]+/pages|doc/.*|doc|pictures|pictures/[^/]+|export/.*)")
SHEET = re.compile(r"/api/doc/(stage/)?([^/]+)/(\d+)")
SAVE_EVERY = 0.5


class OwnLibrary:
    def __init__(self, root: Path):
        import whiteboard_kernel  # 只有这样跑时才要编译好的内核

        root.mkdir(parents=True, exist_ok=True)
        about = {"server": inksync_server.server_field(), "info": {"version": __version__, "port": 0}}
        self.host = whiteboard_kernel.Host(root, about)
        self.merge = whiteboard_kernel.pdf_export
        self.root = root
        self.pictures = PictureFiles(root / "docs")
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
        body = await request.clone(client_max_size=256 << 20).read()
        status, kind, body = await self.reply(request.method, request.path, request.query, body)
        await self.send()
        return web.Response(status=status, content_type=kind, body=body, headers={"Cache-Control": "no-cache"})

    async def reply(self, method, path, query, body):
        """看内容、画页面的在这里做，别的交给内核：和 iPad 外壳的 OwnLibrary.swift 一样分。"""
        sheet = SHEET.fullmatch(path)
        try:
            if method == "POST" and path in ("/api/doc", "/api/doc/stage"):
                about = await asyncio.to_thread(self.take, body, query.get("name", ""))
                about.update(open=path == "/api/doc", folder=query.get("folder", ""))
                return self.host.request("POST", "own/file", json.dumps(about).encode())
            if method == "POST" and path == "/api/pictures":
                done = json.dumps(await asyncio.to_thread(self.pictures.add, body, query.get("src", ""))).encode()
                self.host.request("POST", "own/picture", done)
                return 200, "application/json", done
            if method == "GET" and path.startswith("/api/pictures/"):
                view = self.pictures.view
                body, kind = await asyncio.to_thread(view, path.rsplit("/", 1)[1], int(query.get("w", 4096)))
                return 200, kind, body
            if method == "POST" and path.startswith("/api/export/") and path.endswith("/drawn"):
                kind, body = await asyncio.to_thread(
                    own_export.draw, body, self.root / "docs", self.pictures, self.merge
                )
                return 200, kind, body
            if method == "GET" and sheet:
                staged, name, index = sheet.groups()
                folder = self.root / ("incoming" if staged else "docs")
                file = next((one for one in folder.glob(f"{name}.*")), folder / "没有.pdf")
                body, kind = await asyncio.to_thread(docs.render_page, file, int(index), int(query.get("w", 1200)))
                return 200, kind, body
        except FileNotFoundError:
            return 404, "text/plain", b""
        except DocError as exc:
            again = path != "/api/pictures" or isinstance(exc, Incomplete)
            return 400 if again else 422, "text/plain", str(exc).encode()
        status, kind, body = self.host.request(method, path, body)
        if status != 307:
            return status, kind, body
        path, _, asked = body.decode().partition("?")
        return await self.reply("GET", path, dict(one.split("=") for one in asked.split("&")), b"")

    def take(self, body, name):
        body, ext = store._original(body, name)
        file = self.root / "incoming" / f"{uuid.uuid4().hex}{ext}"
        file.write_bytes(body)
        docs.stand_upright(file)
        info = docs.probe(file, limit=5000)
        return {"id": file.stem, "ext": ext, "name": name, **{key: info[key] for key in ("type", "pages", "total")}}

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
        app[server.HUB_KEY].store.pictures = library.pictures  # 用例从这里看收下了哪些图片
        app.middlewares.insert(1, library.answer)  # 排在挡别的网站的那一个后面
        app.cleanup_ctx.append(library.keep)
        return app

    runner.create_app = create_app
