"""给同一个网络里的 iPad 打开试用页：``python serve.py <存结果的目录> [端口]``。

iPadOS 15 的 Safari 打不开 claude.ai，所以试用页从局域网里的电脑上开。只给出这个目录里的文件，
``POST /save/<名字>`` 把一条 JSON 追加到 ``<名字>.jsonl``。
"""

import http.server
import json
import sys
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = ("shape", "lines")
MAX_BODY = 512 * 1024
MAX_FILE = 50 * 1024 * 1024


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, out, **kwargs):
        self.out = out
        super().__init__(*args, directory=str(HERE), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):  # noqa: N802 - 名字由 http.server 定
        name = self.path.removeprefix("/save/")
        size = int(self.headers.get("Content-Length") or 0)
        if name not in NAMES or not 0 < size <= MAX_BODY:
            self.send_error(400)
            return
        try:
            line = json.dumps(json.loads(self.rfile.read(size)), ensure_ascii=False)
        except ValueError:
            self.send_error(400)
            return
        path = self.out / f"{name}.jsonl"
        if path.exists() and path.stat().st_size > MAX_FILE:
            self.send_error(507)
            return
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8790
    http.server.ThreadingHTTPServer(("", port), partial(Handler, out=out)).serve_forever()
