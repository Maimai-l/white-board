"""服务端的路由表：每个接口的方法、路径、由哪个处理函数答，以及没有权限的设备会不会被拒。

拆分或搬动 ``whiteboard/server.py``、``whiteboard/routes/`` 时靠它确认接口没多、没少、没换人
（docs/backlog/034-decoupling.md 第 5 条）。加接口、改权限时跟着改这张表。
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from whiteboard import ipadshell, netinfo
from whiteboard.config import Config
from whiteboard.server import CONFIG_KEY, create_app
from whiteboard.store import BoardStore

ROUTE_FILES = sorted((Path(__file__).resolve().parents[1] / "whiteboard" / "routes").glob("*.py"))

# 方法、路径、处理函数、只有哪项权限的设备能用（None：谁都能用；connected：现在打开着白板的设备；
# local：只有这台 Mac；paired：配对过的设备，没有配对的一律 401）
ROUTES = [
    ("GET", "/", "handle_index", None),
    ("GET", "/ws", "handle", None),
    ("GET", "/profile.mobileconfig", "handle_profile", None),
    ("GET", "/icon.png", "handle_icon", None),
    ("GET", "/api/qr", "handle_qr", None),
    ("GET", "/ipad", "handle_ipad_page", None),
    ("GET", "/ipad/version", "handle_ipad_version", None),
    ("GET", "/ipad/Whiteboard.ipa", "handle_ipad_ipa", None),
    ("GET", "/api/info", "handle_info", "manage"),
    ("GET", "/api/boards", "handle_boards", "manage"),
    ("POST", "/api/debug", "handle_debug", None),
    ("POST", "/api/recording", "handle_recording", None),
    ("GET", "/api/thumb/{board_id}", "handle_thumb_get", "manage"),
    ("POST", "/api/thumb/{board_id}", "handle_thumb_post", "manage"),
    ("POST", "/api/doc", "handle_doc_upload", "manage"),
    ("POST", "/api/board/{board_id}/pages", "handle_doc_pages_change", "manage"),
    ("POST", "/api/doc/stage", "handle_doc_stage", "manage"),
    ("GET", "/api/doc/stage/{stage_id}/{index}", "handle_doc_stage_page", "manage"),
    ("POST", "/api/doc/stage/{stage_id}", "handle_doc_stage_create", "manage"),
    ("DELETE", "/api/doc/stage/{stage_id}", "handle_doc_stage_drop", "manage"),
    # 正在用的那块白板谁都能看，别的白板要「管理白板」
    ("GET", "/api/doc/{board_id}/original", "handle_doc_original", "manage"),
    ("GET", "/api/doc/{board_id}/text-sizes", "handle_doc_text_sizes", "manage"),
    ("GET", "/api/doc/{board_id}/{index}", "handle_doc_page", "manage"),
    ("GET", "/api/doc/{board_id}/{index}/text", "handle_doc_text_lines", "manage"),
    ("POST", "/api/pictures", "handle_picture_upload", "connected"),
    ("GET", "/api/pictures/{src}", "handle_picture", None),
    ("GET", "/api/export/{board_id}", "handle_doc_export", "export"),
    ("POST", "/api/export/{board_id}", "handle_page_export", "export"),
    ("GET", "/api/export/{board_id}/pages", "handle_export_pages", "export"),
    ("GET", "/sdk/inkpad.js", "handle_sdk", None),
    ("GET", "/api/apps", "handle_apps", None),
    ("GET", "/sketch", "handle_sketch_page", None),
    ("POST", "/api/sketch", "handle_sketch_start", "manage"),
    ("DELETE", "/api/sketch", "handle_sketch_end", "manage"),
    ("GET", "/api/spaces/{name}/boards", "handle_space_boards", "manage"),
    ("GET", "/apps/{name}", "handle_app_file", None),
    ("GET", "/apps/{name}/{tail}", "handle_app_file", None),
    ("GET", "/api/feedback", "handle_list", "local"),
    ("POST", "/api/feedback", "handle_submit", "connected"),
    ("GET", "/api/feedback/log", "handle_log", "connected"),
    ("POST", "/api/feedback/screen", "handle_screen", "local"),
    ("POST", "/api/feedback/login", "handle_login", "local"),
    ("GET", "/api/feedback/{id}", "handle_state", "connected"),
    ("POST", "/api/pair", "handle_claim", None),
    ("POST", "/api/pair/ask", "handle_ask", None),
    ("POST", "/api/pair/leave", "handle_leave", "paired"),
    ("POST", "/api/pair/code", "handle_open", "local"),
    ("DELETE", "/api/pair/code/{code_id}", "handle_close", "local"),
    ("GET", "/api/pair/devices", "handle_devices", "local"),
    ("POST", "/api/pair/devices/{device}", "handle_rename", "local"),
    ("DELETE", "/api/pair/devices/{device}", "handle_remove", "local"),
    # 只给配对过的设备
    ("GET", "/api/sync", "handle_sync_list", "paired"),
    ("GET", "/api/sync/file/{name}", "handle_sync_file_get", "paired"),
    ("PUT", "/api/sync/file/{name}", "handle_sync_file_put", "paired"),
    ("GET", "/api/sync/{board_id}", "handle_sync_get", "paired"),
    ("POST", "/api/sync/{board_id}", "handle_sync_apply", "paired"),
    ("PUT", "/api/sync/{board_id}", "handle_sync_create", "paired"),
    ("GET", "/static", "_handle", None),
    ("GET", "/inksync/version.js", "version_js", None),
    ("GET", "/inksync/{tail}", "handle", None),
]


@pytest.fixture
def app(tmp_path):
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / "data"
    return create_app(config, BoardStore(config.data_dir))


def test_the_route_table(app):
    actual = [(r.method, r.resource.canonical, r.handler.__name__) for r in app.router.routes() if r.method != "HEAD"]
    assert sorted(actual) == sorted(row[:3] for row in ROUTES)
    # aiohttp 给每个 GET 配一个 HEAD
    heads = [(r.resource.canonical, r.handler.__name__) for r in app.router.routes() if r.method == "HEAD"]
    assert sorted(heads) == sorted(row[1:3] for row in ROUTES if row[0] == "GET")
    assert ipadshell.IPA_NAME == "Whiteboard.ipa"


@pytest.mark.parametrize(
    "method, path, handler",
    [
        # 几条路径的样子有重叠，先登记的先匹配：换了顺序就会答错
        ("GET", "/api/doc/stage/3", "handle_doc_page"),
        ("GET", "/api/doc/stage/abc/3", "handle_doc_stage_page"),
        ("GET", "/api/doc/abc/text-sizes", "handle_doc_text_sizes"),
        ("GET", "/api/doc/abc/original", "handle_doc_original"),
        ("GET", "/api/doc/abc/0", "handle_doc_page"),
        ("GET", "/api/doc/stage/text-sizes", "handle_doc_text_sizes"),
        ("GET", "/api/feedback/log", "handle_log"),
        ("GET", "/inksync/version.js", "version_js"),
        ("GET", "/apps/demo", "handle_app_file"),
        ("GET", "/apps/demo/", "handle_app_file"),
    ],
)
def test_overlapping_paths_reach_the_right_handler(app, method, path, handler):
    async def main():
        match = await app.router.resolve(make_mocked_request(method, path))
        return match.handler.__name__

    assert asyncio.run(main()) == handler


@pytest.mark.parametrize("granted", [None, "manage", "export"])
def test_each_route_asks_for_its_own_permission(app, monkeypatch, granted):
    """局域网上的设备没有某项权限时，要这项权限的接口一律 403，其余的不拦。"""
    monkeypatch.setattr(netinfo, "is_local_request", lambda request: False)
    if granted:
        app[CONFIG_KEY].set_remote_permission(granted, True)

    async def main():
        async with TestClient(TestServer(app)) as client:
            for method, path, _handler, needs in ROUTES:
                url = path.format(
                    board_id="other",
                    stage_id="gone",
                    index="0",
                    name="demo",
                    tail="x",
                    id="1",
                    src="0" * 40,
                    code_id="0",
                    device="pad",
                )
                response = await client.request(method, url, data=b"{}", allow_redirects=False)
                refused = response.status == 403 and await response.text() == "这台设备没有这个权限"
                if needs == "paired":
                    assert response.status == 401, (method, path)
                    continue
                assert refused == (needs is not None and needs != granted), (method, path, response.status)

    asyncio.run(main())


def imports_of(path):
    """一个路由模块引用了哪些模块：同一个包里的写作 ``.docs``，whiteboard/ 里的写作 ``..docs``。"""
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            dots = "." * node.level
            yield from [dots + node.module] if node.module else [dots + alias.name for alias in node.names]


def test_route_modules_depend_on_each_other_in_one_direction():
    """各条线各改各的文件靠的就是这个：路由模块不回头引用 server，彼此也不绕圈（函数里面的引用也算）。"""
    allowed = {
        "common": set(),
        "access": {".common"},
        "shell": {".common"},
        "apps": {".common", ".access"},
        "diagnostics": {".common", ".access"},
        "docs": {".common", ".access"},
        "export": {".common", ".access"},
        "feedback": {".common", ".access"},
        "pairing": {".common", ".access"},
        "pictures": {".common", ".access"},
        "sync": {".common", ".access", ".docs"},
        "pages": {".common", ".access", ".apps", ".diagnostics", ".docs"},
    }
    found = {path.stem: set(imports_of(path)) for path in ROUTE_FILES if path.stem != "__init__"}
    assert set(found) == set(allowed)
    for name, imports in found.items():
        assert "..server" not in imports, name
        assert {item for item in imports if not item.startswith("..")} <= allowed[name], name
        # 读 PDF 和导出只在这两个模块里，挪进单独的进程时别处不用动（034 第 13 条）
        if name not in ("docs", "export"):
            assert not imports & {"..docs", "..export", "..pagination"}, name
