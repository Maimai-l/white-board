"""假的 iPad App：页面由它给，不由 Mac 给（docs/ipad-shell.md 第 13 节）。

照着 ipad/Whiteboard/PageHost.swift 做同样的事，页面分不出来：

- 页面的文件从仓库里拿，Mac 在不在都一样；
- 别的请求转给 Mac，连不上就断开；
- 页面用 ``postMessage`` 要的 WebSocket 由它去连，不带 Origin；
- 没送到的操作记在一个文件里（``kept``），一行一次改动，只往后加。

真的协议处理器、代连和写文件在 iPad 模拟器里另外查（tools/ipad_offline/check.sh）。
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import aiohttp
from aiohttp import web

ROOT = Path(__file__).resolve().parents[2]
PAGES = {"static": ROOT / "whiteboard/web/static", "inksync": ROOT / "packages/inksync/inksync/web"}

# 页面里的那一半：App 用 WKUserScript 放的对象，和收消息的那个口
SHIM = """
(() => {
  if (location.port !== "%(port)d") return;
  const sockets = new Map();
  const app = (window.whiteboardApp = { mac: { host: "127.0.0.1", port: %(mac)d, name: "" } });
  const handle = (message) => {
    if (message.type === "socket") {
      const { id, act, text } = message;
      if (act === "open") {
        const ws = new WebSocket(`ws://${location.host}/_app/ws`);
        sockets.set(id, ws);
        ws.onopen = () => app.socket(id, "open");
        ws.onmessage = (event) => app.socket(id, "message", event.data);
        ws.onclose = () => app.socket(id, "close");
        return;
      }
      const ws = sockets.get(id);
      if (!ws) return;
      if (act === "send") ws.send(text);
      else {
        sockets.delete(id);
        ws.onclose = null;
        ws.close();
      }
    } else if (message.type.startsWith("pair")) {
      (window.__pairAsked = window.__pairAsked || []).push(message);
    } else if (message.type === "keep") {
      // 真的 App 里消息发出去就归 App 了，页面没了也写得完：这里用同步请求，效果一样
      const request = new XMLHttpRequest();
      const text = JSON.stringify(message);
      try {
        request.open("POST", "/_app/keep", false);
        request.send(text);
      } catch {
        navigator.sendBeacon("/_app/keep", text); // 页面正在关：Chromium 不让发同步请求
      }
    }
  };
  // WKURLSchemeHandler 收不到 Blob、File、FormData 的内容（tools/ipad_probe 在 iOS 15.5 和 18.2 上试过），送到的是空的
  const plain = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const lost = init.body instanceof Blob || init.body instanceof FormData;
    return plain(input, lost ? { ...init, body: "" } : init);
  };
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (body) {
    return send.call(this, body instanceof Blob || body instanceof FormData ? "" : body);
  };
  window.webkit = { messageHandlers: { whiteboard: { postMessage: handle } } };
})();
"""


class FakeApp:
    def __init__(self, mac_port, folder, build="app"):
        self.mac_port = mac_port
        self.kept = Path(folder) / "unsent.jsonl"
        self.build = build
        self.posts = []  # 页面 POST 过来、转给 Mac 的：(路径, 类型, 内容)
        self.asked = []  # 转给 Mac 的 GET
        self.port = 0
        self.lines = []  # 现在的每条连接：(页面那头, Mac 那头)
        self.sent = []  # 页面发给 Mac 的每条消息是哪一种，按先后
        self.absent = set()  # 这几块的 PDF 还没有下载（iPad 自己的白板库在名单里标着）
        self.withheld = None  # 压着不转给 Mac 的消息：(哪一种, [(Mac 那头, 内容)…])
        self._ready = threading.Event()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="fake-app", daemon=True)
        self._thread.start()
        assert self._ready.wait(15), "假的 App 没起来"

    @property
    def shim(self):
        return SHIM % {"port": self.port, "mac": self.mac_port}

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/?role=ipad"

    def unsent(self):
        """文件里还有哪些没送到的操作（和 app-host.js 的 Keeper.load 一样算）。"""
        found = {}
        for line in self.kept.read_text("utf-8").split("\n") if self.kept.exists() else []:
            if not line.strip():
                continue
            try:
                change = json.loads(line)
            except ValueError:
                continue
            for item in change.get("put", []):
                found[item["cid"]] = item
            for cid in change.get("drop", []):
                found.pop(cid, None)
        return list(found.values())

    def withhold(self, kind):
        """从现在起，页面发给 Mac 的 ``kind`` 消息压着不转：Mac 答得慢，或者一直没有回应。"""
        self.withheld = (kind, [])

    def lose_mac(self):
        """Mac 还开着，但这台 iPad 找不到它了（离开了家里的 Wi-Fi）。返回让它回来的函数。"""
        port, self.mac_port = self.mac_port, 1  # 没有服务用 1 号端口
        self.cut()

        def back():
            self.mac_port = port

        return back

    def let_go(self):
        """压着的现在都转给 Mac。"""
        _, held = self.withheld
        self.withheld = None

        async def send():
            for mac, text in held:
                await mac.send_str(text)

        asyncio.run_coroutine_threadsafe(send(), self._loop).result(10)

    def cut(self):
        """现在的连接都断开，页面会再连。"""

        async def close():
            for page, _ in list(self.lines):
                await page.close()

        asyncio.run_coroutine_threadsafe(close(), self._loop).result(10)

    def stop(self):
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)

    # -------------------------------------------------------------- 服务

    def _run(self):
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._start())
        self._ready.set()
        self._loop.run_forever()
        self._loop.run_until_complete(self._session.close())
        self._loop.run_until_complete(self._runner.cleanup())
        self._loop.close()

    async def _start(self):
        app = web.Application(client_max_size=1 << 30)
        app.router.add_get("/", self._index)
        app.router.add_get("/inksync/version.js", self._version)
        app.router.add_get("/{folder:static|inksync}/{path:.+}", self._page)
        app.router.add_get("/_app/unsent", self._unsent)
        app.router.add_get("/_app/space", self._space)
        app.router.add_post("/_app/keep", self._keep)
        app.router.add_get("/_app/index", self._mac_index)
        app.router.add_get("/_app/ws", self._socket)
        app.router.add_route("*", "/{path:.*}", self._forward)
        self._session = aiohttp.ClientSession(auto_decompress=True)
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = self._runner.addresses[0][1]

    async def _index(self, _request):
        html = (ROOT / "whiteboard/web/index.html").read_text("utf-8")
        html = html.replace("{{ROLE}}", "ipad").replace("{{PERMS}}", "").replace("{{BUILD}}", self.build)
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def _version(self, _request):
        text = (
            f'export const VERSION = "0";\nexport const BUILD = {json.dumps(self.build)};\nexport const PROTOCOL = 2;\n'
        )
        return web.Response(text=text, content_type="text/javascript", headers={"Cache-Control": "no-store"})

    async def _page(self, request):
        path = PAGES[request.match_info["folder"]] / request.match_info["path"]
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})

    async def _unsent(self, _request):
        return web.Response(body=self.kept.read_bytes() if self.kept.exists() else b"")

    async def _space(self, _request):
        return web.json_response({"documents": 18_200_000})

    async def _keep(self, request):
        message = json.loads(await request.text())
        if message.get("whole"):
            self.kept.write_text(message["text"] + "\n" if message["text"] else "", "utf-8")
        else:
            with self.kept.open("a", encoding="utf-8") as handle:
                handle.write("\n" + message["text"] + "\n")
        return web.Response()

    async def _mac_index(self, request):
        return await self._ask(request, "/?role=ipad&home=1")

    async def _forward(self, request):
        return await self._ask(request, request.raw_path)

    async def _ask(self, request, path):
        body = await request.read()
        if request.method == "POST":
            self.posts.append((path, request.headers.get("Content-Type", ""), body))
        else:
            self.asked.append(path)
        headers = {k: v for k, v in request.headers.items() if k in ("Content-Type", "User-Agent", "Accept")}
        try:
            async with self._session.request(
                request.method, f"http://127.0.0.1:{self.mac_port}{path}", data=body or None, headers=headers
            ) as answer:
                keep = ("Content-Type", "Content-Disposition", "Cache-Control")
                return web.Response(
                    status=answer.status,
                    body=await answer.read(),
                    headers={k: v for k, v in answer.headers.items() if k in keep},
                )
        except aiohttp.ClientError:
            request.transport.abort()  # 页面的 fetch 失败，和网络断了一样
            return web.Response(status=502)

    async def _socket(self, request):
        try:
            mac = await self._session.ws_connect(f"ws://127.0.0.1:{self.mac_port}/ws", max_msg_size=0)
        except aiohttp.ClientError:
            raise web.HTTPBadGateway() from None
        page = web.WebSocketResponse(max_msg_size=0)
        await page.prepare(request)

        self.lines.append((page, mac))

        async def pump(source, target):
            async for message in source:
                if message.type != aiohttp.WSMsgType.TEXT:
                    continue
                if target is mac:
                    kind = json.loads(message.data).get("t")
                    self.sent.append(kind)
                    if self.withheld and kind == self.withheld[0]:
                        self.withheld[1].append((mac, message.data))
                        continue
                text = message.data
                if self.absent and target is page:
                    said = json.loads(text)
                    for board in said.get("boards") or []:
                        if board["id"] in self.absent:
                            board["absent"] = True
                    text = json.dumps(said, ensure_ascii=False)
                await target.send_str(text)

        ways = [asyncio.ensure_future(pump(page, mac)), asyncio.ensure_future(pump(mac, page))]
        await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        for way in ways:
            way.cancel()
        await asyncio.gather(*ways, return_exceptions=True)
        self.lines.remove((page, mac))
        await mac.close()
        await page.close()
        return page
