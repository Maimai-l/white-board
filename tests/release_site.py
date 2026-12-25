"""假的 GitHub Release：正式版 v1.3.6 的附件放在 ``/v1.3.6/`` 下面（whiteboard/webpatch.py 从那里取界面补丁）。"""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

import web_bundle
from tools import web_patch
from whiteboard import __version__, webpatch


class Site:
    """``files`` 是现在有的附件，没有的是 404；``status`` 不是 200 时都回它；``drip`` 是每传一点停多少秒。"""

    def __init__(self):
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - http.server 的方法名
                site.answer(self)

            def log_message(self, *args):  # 不往标准错误里写
                pass

        self.files: Dict[str, bytes] = {}
        self.status, self.drip, self.cut = 200, 0.0, 0
        self.asked: List[Tuple[str, Dict[str, str]]] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self.url = self.of(__version__)
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def of(self, version: str) -> str:
        return f"http://127.0.0.1:{self.port}/v{version}"

    def answer(self, request: BaseHTTPRequestHandler) -> None:
        self.asked.append((request.path, dict(request.headers)))
        data: Optional[bytes] = self.files.get(request.path.lstrip("/"))
        status = self.status if self.status != 200 else 200 if data is not None else 404
        body = data if status == 200 else b""
        request.send_response(status)
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        if self.cut and len(body) > self.cut:  # 传到一半断了
            request.wfile.write(body[: self.cut])
            request.close_connection = True
            return
        try:
            for at in range(0, len(body), 1000 if self.drip else max(1, len(body))):
                request.wfile.write(body[at : at + (1000 if self.drip else len(body))])
                time.sleep(self.drip)
        except OSError:  # 忽略：对方嫌太久、太大，自己断了
            pass

    def put(self, archive: bytes, patch: int, app: str = __version__) -> str:
        """先传包，再换清单。返回包的附件名。"""
        name, listing = web_patch.listing(archive, app, patch)
        self.files[f"v{app}/{name}"] = archive
        self.files[f"v{app}/{webpatch.LIST}"] = listing
        return name

    def publish(self, patch: int, edits: Any = None, app: str = __version__, key: Any = web_bundle.KEY) -> str:
        """和发补丁的工具（tools/web_patch.py）做的一样。"""
        return self.put(web_patch.pack(web_bundle.edited(edits), app, patch, key), patch, app)

    def fetched(self, name: str) -> int:
        """包被取过几次。"""
        return sum(path.endswith(f"/{name}") for path, _headers in self.asked)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
