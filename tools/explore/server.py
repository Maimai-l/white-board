"""给随机测试用的服务端：临时目录里摆好几块有内容的白板，用完就删，不碰这台机器上的白板，也不会真的提交反馈。

python tools/explore/server.py --port 8899
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "packages" / "inksync", ROOT / "tests"):
    sys.path.insert(0, str(path))
os.environ["WHITEBOARD_GH"] = ""  # 当作没有装 gh：随机点到「提交反馈」也发不出去

SAMPLES = ROOT / "tests" / "fixtures" / "compat" / "data"
PAGE = "<!doctype html><meta charset=utf-8><title>练习</title><p>练习</p>"


@contextlib.contextmanager
def running(port=None):
    """起一个服务端，交出 ``(地址, 白板编号, 线程)``：编号里 ``note`` 是笔记，``doc`` 是三页的文档。"""
    from e2e.support import start_server
    from fixtures.paper_pdf import paper_pdf

    folder = Path(tempfile.mkdtemp(prefix="whiteboard-explore-"))
    try:
        shutil.copytree(SAMPLES, folder / "data")
        (folder / "data" / "apps" / "quiz").mkdir(parents=True)
        (folder / "data" / "apps" / "quiz" / "index.html").write_text(PAGE, "utf-8")
        thread = start_server(folder, port=port)
        try:
            address = f"http://127.0.0.1:{thread.port}"
            upload = urllib.request.Request(f"{address}/api/doc?name=paper.pdf", data=paper_pdf(3), method="POST")
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(upload, timeout=60) as reply:
                doc = json.load(reply)["board"]["id"]
            yield address, {"note": "compatnote01", "doc": doc}, thread
        finally:
            thread.stop()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int)
    with running(parser.parse_args().port) as (address, boards, _):
        print(address, json.dumps(boards), flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            while True:
                time.sleep(3600)


if __name__ == "__main__":
    main()
