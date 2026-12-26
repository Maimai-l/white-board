"""向白板的每个接口发随机的、不合格的请求，服务端不能报 5xx。用 Schemathesis 造请求。

    python tools/explore/api.py [秒数，默认 60]

接口的清单从服务端的路由表取，新加的接口自动在内；请求体长什么样写在 ``BODIES`` 里，没写的按任意内容发。
要有 uv（``uvx`` 会取 Schemathesis）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import server

VERSION = "4.36.5"
WORD = {"type": "string"}
WHOLE = {"type": "integer"}
FRAME = {"type": "object", "properties": {key: {"type": "number"} for key in ("x", "y", "w", "h")}}

# 路径里的编号：一半真的，一半乱写，不然全是 404，走不到里面
QUERY = {
    "/api/export/{board_id}/pages": {"paper": WORD},
    "/api/export/{board_id}": {"format": {"enum": ["pdf", "png", "zip", "wbz"]}, "select": WORD, "dpi": WORD},
    "/api/doc": {"name": WORD, "folder": WORD},
    "/api/doc/stage": {"name": WORD},
    "/api/doc/stage/{stage_id}/{index}": {"w": WORD},
    "/api/doc/{board_id}/{index}": {"w": WORD},
    "/api/spaces/{name}/boards": {"offset": WORD, "limit": WORD},
    "/api/qr": {"url": WORD, "text": WORD},
    "/api/feedback/log": {"model": WORD, "os": WORD, "shell": WORD, "client": WORD},
    "/profile.mobileconfig": {"host": WORD},
    "/": {"role": WORD, "board": WORD, "home": WORD},
}


def thing(**properties):
    return {"type": "object", "properties": properties}


def many(items):
    return {"type": "array", "items": items, "maxItems": 5}


# (方法, 路径): (内容类型, 请求体)
BODIES = {
    ("post", "/api/export/{board_id}"): (
        "application/json",
        thing(
            format={"enum": ["pdf", "png", "zip", "wbz"]},
            frames={"anyOf": [{"enum": ["auto", "whole"]}, many(FRAME)]},
            select=many(WHOLE),
            dpi={"type": "number"},
            paper={"anyOf": [{"enum": ["a4", "a3", "letter", "content"]}, many({"type": "number"})]},
            background={"type": "boolean"},
        ),
    ),
    ("post", "/api/board/{board_id}/pages"): (
        "application/json",
        thing(action={"enum": ["insert-after", "insert-before", "delete"]}, page=WHOLE),
    ),
    ("post", "/api/doc/stage/{stage_id}"): (
        "application/json",
        thing(pages=many(WHOLE), blanks={"type": "boolean"}, folder=WORD),
    ),
    ("post", "/api/recording"): ("application/json", thing(name=WORD, events=many({}))),
    ("post", "/api/feedback"): (
        "multipart/form-data",
        {
            **thing(
                meta=thing(
                    id=WORD,
                    text=WORD,
                    submitted_at={"type": "number"},
                    sent_at={"type": "number"},
                    device=thing(model=WORD, os=WORD),
                    log={"type": "boolean"},
                ),
                screen={"type": "string", "format": "binary"},
            ),
            "required": ["meta"],
        },
    ),
    ("post", "/api/doc"): ("application/octet-stream", {"type": "string", "format": "binary"}),
    ("post", "/api/doc/stage"): ("application/octet-stream", {"type": "string", "format": "binary"}),
    ("post", "/api/pictures"): ("application/octet-stream", {"type": "string", "format": "binary"}),
    ("post", "/api/thumb/{board_id}"): ("application/octet-stream", {"type": "string", "format": "binary"}),
}
# 没有装 gh 时登录按设计回 503
SKIP = {("post", "/api/feedback/login")}


def described(app, boards):
    """路由表换成 OpenAPI。"""
    known = {
        "board_id": list(boards.values()) + ["compatboard01", "compatempty1"],
        "index": ["0", "1", "2", "-1", "99999999999999999999"],
        "name": ["quiz"],
    }
    paths = {}
    for route in app.router.routes():
        method, path = route.method.lower(), route.resource.canonical if route.resource else ""
        if method not in ("get", "post", "put", "patch", "delete") or not path or (method, path) in SKIP:
            continue
        path = path.replace("{tail:.*}", "{tail}").replace("{tail:.+}", "{tail}")
        names = [part[1:-1] for part in path.split("/") if part.startswith("{") and part.endswith("}")]
        parameters = [
            {"name": name, "in": "path", "required": True, "schema": {"anyOf": [{"enum": known[name]}, WORD]}}
            if name in known
            else {"name": name, "in": "path", "required": True, "schema": WORD}
            for name in names
        ]
        parameters += [{"name": name, "in": "query", "schema": schema} for name, schema in QUERY.get(path, {}).items()]
        operation = {"parameters": parameters, "responses": {"default": {"description": ""}}}
        if method != "get":
            kind, schema = BODIES.get((method, path), ("application/json", {}))
            operation["requestBody"] = {"required": True, "content": {kind: {"schema": schema}}}
        paths.setdefault(path, {})[method] = operation
    return {"openapi": "3.0.3", "info": {"title": "whiteboard", "version": "1"}, "paths": paths}


def uvx():
    """系统里装的，或者和这个 python 装在一起的（CI 的容器里）。"""
    beside = Path(sys.executable).with_name("uvx")
    return shutil.which("uvx") or str(beside)


def main():
    seconds = sys.argv[1] if len(sys.argv) > 1 else "60"
    with server.running() as (address, boards, thread), tempfile.TemporaryDirectory() as folder:
        described_in = Path(folder) / "openapi.json"
        described_in.write_text(json.dumps(described(thread.app, boards)), "utf-8")
        command = [uvx(), f"schemathesis@{VERSION}", "run", str(described_in), "--url", address]
        command += ["--checks", "not_a_server_error", "--phases", "examples,coverage,fuzzing", "--max-time", seconds]
        command += ["--mode", "all", "--continue-on-failure", "--warnings", "off", "--no-color"]
        # 服务端就在本机，不走系统设置里的代理；uvx 取包时要走，所以只对本机免掉
        env = {**os.environ, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        # 它在当前目录里记一份例子（.schemathesis/），放进用完就删的目录
        return subprocess.run(command, env=env, cwd=folder).returncode


if __name__ == "__main__":
    sys.exit(main())
