"""aiohttp 服务端的组装：中间件、同步通道和各个路由模块（``whiteboard/routes/``）。

别处要用的名字都从这里导入（``runner.py``、``app.py`` 和测试），不用知道它在哪个路由模块里。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Set

from aiohttp import WSCloseCode, web
from inksync import Spaces, guard_middleware, mount, serve_sdk
from inksync import server as inksync_server

from . import __version__, netinfo, websign
from .config import Config
from .hub import Hub
from .routes import access, apps, diagnostics, docs, export, feedback, interface, pages, pictures, shell
from .routes.access import authenticate, permissions, refresh_permissions  # noqa: F401
from .routes.apps import list_apps, space_factory  # noqa: F401
from .routes.common import CONFIG_KEY, HUB_KEY, SPACES_KEY, WEB_DIR
from .routes.diagnostics import running_build
from .routes.interface import WATCH_KEY, WEB_KEY
from .routes.docs import OpenFileError, open_local_file, stage_local_file  # noqa: F401
from .routes.pages import detect_role  # noqa: F401
from .store import BoardStore
from .webbundle import FOLDER, WebFiles
from .webwatch import Watch

log = logging.getLogger(__name__)

# recordings/ 里最多留几份、总共多大；超出时删掉最旧的
MAX_RECORDINGS = 50
MAX_RECORDINGS_BYTES = 256 * 1024 * 1024


def prune_recordings(folder: Path) -> None:
    """按上面的上限清理录像。"""
    diagnostics.prune_recordings(folder, MAX_RECORDINGS, MAX_RECORDINGS_BYTES)


def server_info(request: web.Request) -> Dict[str, Any]:
    """握手时发给客户端的服务端信息。

    版本号由服务端给，不靠 pywebview 那条本地接口：那边取到的只在 Mac 窗口里有，
    而且每来一条 switch / sync 都要重新取一次。
    """
    config: Config = request.app[CONFIG_KEY]
    return {
        "version": __version__,
        "hostname": netinfo.local_hostname(),
        "port": config.port,
        "urls": netinfo.candidate_urls(config.port),
        "data_dir": str(config.data_dir),
    }


@web.middleware
async def revalidate_static(request: web.Request, handler):
    """前端文件必须每次回源确认。

    否则 Safari 会按启发式规则把 js / css 缓存住，Mac 上更新了代码，
    iPad 的主屏图标点开还是旧的。局域网里多一次 304 的开销可以忽略。
    """
    # 装过界面包时用包里的那份（webbundle.py），平时是 None
    try:
        replaced = interface.static_file(request) if request.path.startswith("/static/") else None
        response = replaced or await handler(request)
    except web.HTTPNotFound:
        interface.note_missing(request)
        raise
    if request.path.startswith(("/static/", "/apps/")):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


# 换界面时正在断开的连接，留着引用免得做到一半被回收
_closing: Set[asyncio.Task] = set()


def _reconnect(app: web.Application) -> None:
    """换了界面：断开所有连接，页面马上会重新连上，那时看到构建号变了，自己重新载入。没送到的笔迹在页面那边留着。"""
    for space in app[SPACES_KEY].hubs().values():
        for conn in space.connections():
            task = asyncio.ensure_future(conn.ws.close(code=WSCloseCode.SERVICE_RESTART, message=b"new interface"))
            _closing.add(task)
            task.add_done_callback(_closed)


def _closed(task: asyncio.Task) -> None:
    _closing.discard(task)
    if not task.cancelled() and task.exception() is not None:
        log.debug("server._reconnect：有一条连接关不掉：%r", task.exception())


def create_app(config: Config, store: Optional[BoardStore] = None) -> web.Application:
    store = store or BoardStore(config.data_dir)
    app = web.Application(
        client_max_size=pages.MAX_THUMB_BYTES + 4096,
        # 先挡住浏览器里其他网页发来的请求：本机来的请求有全部权限（见 inksync.guard）
        middlewares=[guard_middleware(allowed_hosts=config.allowed_hosts), revalidate_static],
    )
    app[CONFIG_KEY] = config
    # 界面包和配置文件放在一起，不跟着存储目录走
    files = app[WEB_KEY] = WebFiles(config.path.parent / FOLDER, running_build(), websign.verify)
    app[WATCH_KEY] = Watch(files)
    # 前端据构建号判断页面是不是旧的（服务端升级、换了界面以后，开着的页面会重新载入）
    inksync_server.BUILD = files.build
    hub = Hub(store)
    app[HUB_KEY] = hub
    # 每次按名字取，而不是在这里存下函数本身：测试会替换 permissions
    app[access.PERMISSIONS_KEY] = lambda request: permissions(request)
    app[diagnostics.PRUNE_KEY] = prune_recordings

    spaces = mount(app, Spaces(space_factory(config, hub)), path="/ws", authenticate=authenticate, info=server_info)
    app[SPACES_KEY] = spaces
    hub.open_cores = lambda: list({id(core): core for core in (hub.core, *spaces.hubs().values())}.values())
    for module in (pages, shell, diagnostics, docs, pictures, export, apps, feedback, interface):
        module.setup(app)
    app.router.add_static("/static/", WEB_DIR / "static", name="static")
    serve_sdk(app, prefix="/inksync/", find=interface.sdk_file(files))
    files.on_switch.append(lambda _window: _reconnect(app))

    async def _on_startup(_app: web.Application) -> None:
        spaces.get("")  # 用户空间一直开着
        hub.start_maintenance()  # 回收站：启动时清理一次过期的，之后每小时一次

    async def _on_cleanup(_app: web.Application) -> None:
        await hub.stop_maintenance()

    app.on_startup.append(_on_startup)
    app.on_cleanup.append(_on_cleanup)
    return app
