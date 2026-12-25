"""别的应用：嵌入用的模块、速写页面、已安装应用的文件，和每个应用自己的白板空间。"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web
from inksync import DefaultPolicy, FileStorage
from inksync.hub import Hub as CoreHub

from .. import models
from ..config import Config
from ..hub import SKETCH_ID, Hub, perms_of
from .access import require
from .common import CONFIG_KEY, HUB_KEY, SPACES_KEY, log
from .interface import WEB_KEY


class AppPolicy(DefaultPolicy):
    """已安装应用的空间：能写字就能打开和新建（有速率限制），改元数据和解除只读要「管理白板」。"""

    def can_edit_meta(self, who, meta, patch):
        return "manage" in perms_of(who)

    def can_unlock(self, who, meta):
        return "manage" in perms_of(who)

    def create_limit(self, who):
        return None if "manage" in perms_of(who) else (60, 60.0)


def space_factory(config: Config, hub: Hub):
    """空串是用户自己的白板；已安装应用的名字各是一个空间（spaces/<应用名>/）。"""

    def factory(name: str):
        if name == "":
            return hub.core
        if not models.APP_RE.match(name) or name not in list_apps(config):
            return None
        return CoreHub(FileStorage(config.data_dir / "spaces" / name), policy=AppPolicy())

    return factory


def apps_dir(config: Config) -> Path:
    """其他应用的静态文件：存储目录下的 apps/，每个应用一个文件夹。"""
    return config.data_dir / "apps"


def list_apps(config: Config) -> list:
    """装好的应用：apps/ 下名字合法、带 index.html 的文件夹。"""
    root = apps_dir(config)
    try:
        entries = sorted(root.iterdir())
    except FileNotFoundError:  # 忽略：还没装过应用时没有 apps 文件夹
        return []
    except OSError as exc:
        log.warning("server.list_apps：读不了 %s：%s", root, exc)
        return []
    return [
        entry.name
        for entry in entries
        if entry.is_dir() and models.APP_RE.match(entry.name) and (entry / "index.html").is_file()
    ]


async def handle_sdk(request: web.Request) -> web.Response:
    """嵌入用的手写板模块（1.0.1 的地址）。跳转到 inksync 提供的入口。"""
    raise web.HTTPFound("/inksync/inkpad.js")


async def handle_sketch_page(request: web.Request) -> web.Response:
    """速写页面：Edge 插件的弹出页里嵌的就是它，也可以直接在浏览器里打开。"""
    return web.FileResponse(request.app[WEB_KEY].page("sketch.html"), headers={"Cache-Control": "no-store"})


async def handle_sketch_start(request: web.Request) -> web.Response:
    """开始（或继续）速写：跟随的设备切到速写板。需要「管理白板」权限，因为它会让 iPad 换白板。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    meta = await hub.start_sketch()
    return web.json_response({"board": meta, "id": SKETCH_ID})


async def handle_sketch_end(request: web.Request) -> web.Response:
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    return web.json_response({"ended": await hub.end_sketch()})


async def handle_apps(request: web.Request) -> web.Response:
    """已装的应用和当前的 iPad 首页。只是名字，不需要权限。"""
    config: Config = request.app[CONFIG_KEY]
    return web.json_response({"apps": list_apps(config), "ipad_home": config.ipad_home})


async def handle_space_boards(request: web.Request) -> web.Response:
    """``/api/spaces/<应用>/boards?offset=&limit=``：某个应用空间里的白板，按更新时间从新到旧。"""
    require(request, "manage")
    name = request.match_info["name"]
    space = request.app[SPACES_KEY].get(name) if name else None
    if space is None:
        raise web.HTTPNotFound()
    try:
        offset = max(0, int(request.query.get("offset", "0")))
        limit = max(1, min(500, int(request.query.get("limit", "100"))))
    except ValueError:
        raise web.HTTPBadRequest()
    return web.json_response({"boards": space.list_boards(offset=offset, limit=limit), "total": space.count()})


async def handle_app_file(request: web.Request) -> web.StreamResponse:
    """``/apps/<应用>/<路径>``：应用的静态文件。目录返回其中的 index.html。"""
    config: Config = request.app[CONFIG_KEY]
    name = request.match_info["name"]
    if not models.APP_RE.match(name):
        raise web.HTTPNotFound()
    root = (apps_dir(config) / name).resolve()
    tail = request.match_info.get("tail", "")
    if not tail and not request.path.endswith("/"):
        raise web.HTTPFound(f"/apps/{name}/")
    target = (root / tail).resolve()
    # 不能用 .. 或符号链接跑出这个应用自己的文件夹
    if target != root and root not in target.parents:
        raise web.HTTPNotFound()
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(target, headers={"Cache-Control": "no-cache"})


def setup(app: web.Application) -> None:
    app.router.add_get("/sdk/inkpad.js", handle_sdk)
    app.router.add_get("/api/apps", handle_apps)
    app.router.add_get("/sketch", handle_sketch_page)
    app.router.add_post("/api/sketch", handle_sketch_start)
    app.router.add_delete("/api/sketch", handle_sketch_end)
    app.router.add_get("/api/spaces/{name}/boards", handle_space_boards)
    app.router.add_get("/apps/{name}", handle_app_file)
    app.router.add_get("/apps/{name}/{tail:.*}", handle_app_file)
