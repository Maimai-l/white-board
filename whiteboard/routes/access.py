"""谁能做什么：请求来自哪台设备、有哪几项权限。路由只从这里问，换判断办法时只改这里。"""

from __future__ import annotations

import json
from typing import Callable, FrozenSet, Optional

from aiohttp import web
from inksync import Principal
from inksync.hub import Conn

from .. import netinfo
from ..config import REMOTE_PERMISSIONS, Config
from ..hub import Hub
from ..pairing import Pairing
from .common import CONFIG_KEY, HUB_KEY, SPACES_KEY

# 怎么判断权限，由 server.create_app 放进 app（平时就是下面的 permissions）
PERMISSIONS_KEY: "web.AppKey[Callable[[web.Request], FrozenSet[str]]]" = web.AppKey("permissions")
PAIRING_KEY: "web.AppKey[Pairing]" = web.AppKey("pairing")


def paired(request: web.Request) -> Optional[str]:
    """请求来自哪台配对过的设备，没有配对是 None。"""
    return request.app[PAIRING_KEY].of(request.headers.get("Authorization", ""))


def permissions(request: web.Request) -> FrozenSet[str]:
    """这个请求被允许做哪几件事。

    本机全给；局域网上的别的设备默认什么都不给，只能写字——换白板、改设置、
    导出都走不通。判断看的是 TCP 对端地址，不是 ``?role=`` 或者握手里那个
    role：那两样客户端想填什么填什么。要放开哪一项，在 Mac 的白板设置里
    一项一项开，见 ``config.REMOTE_PERMISSIONS``。

    配对过的设备也全给：它自己就有一份一样的白板库。

    检查更新和选存储目录不在这里：它们走 pywebview 的本地接口，别的设备本来
    就够不着。
    """
    if netinfo.is_local_request(request) or paired(request):
        return frozenset(REMOTE_PERMISSIONS)
    config: Config = request.app[CONFIG_KEY]
    return frozenset(name for name, on in config.remote_permissions.items() if on)


def granted(request: web.Request) -> FrozenSet[str]:
    """这个 app 上，这个请求有哪几项权限。路由都问它，不直接调 :func:`permissions`。"""
    return request.app[PERMISSIONS_KEY](request)


def authenticate(request: web.Request) -> Principal:
    """连接的身份：是否本机，以及四项权限（docs/protocol.md「权限」）。"""
    return Principal(
        id=None,
        local=netinfo.is_local_request(request),
        address=getattr(request, "remote", None) or "",
        attrs={"perms": granted(request)},
    )


def _refused() -> web.HTTPForbidden:
    return web.HTTPForbidden(text="这台设备没有这个权限")


def require(request: web.Request, permission: str) -> None:
    if permission not in granted(request):
        raise _refused()


def require_local(request: web.Request) -> None:
    """只给这台 Mac：没有哪项权限能放开给别的设备。"""
    if not netinfo.is_local_request(request):
        raise _refused()


def require_paired(request: web.Request) -> str:
    """只给配对过的设备，返回它的编号。"""
    device = paired(request)
    if device is None:
        # 说明是哪个白板库：iPad 只有在配对的那个这么回答时，才当成在 Mac 上移除了
        library = request.app[HUB_KEY].shared.id()
        raise web.HTTPUnauthorized(text=json.dumps({"library": library}), content_type="application/json")
    return device


def require_connected(request: web.Request) -> Optional[Conn]:
    """只给现在打开着白板的设备，返回它的连接。

    ``client`` 参数是页面握手时用的编号，那条连接还在、又是从同一个地址来的才算。本机总是可以，没有连接时返回 None。
    """
    conn = request.app[HUB_KEY].clients.get(request.query.get("client", ""))
    if conn is not None and conn.principal is not None and conn.principal.address == (request.remote or ""):
        return conn
    if not netinfo.is_local_request(request):
        raise _refused()
    return None


async def refresh_permissions(app: web.Application) -> None:
    """Mac 上改了其他设备的权限：已连接的设备立即按新设置生效，界面入口随之更新。"""
    hub: Hub = app[HUB_KEY]
    changed = await hub.core.reauthenticate(authenticate)
    await hub.send_perms(changed)
    for name, space in app[SPACES_KEY].hubs().items():
        if name:
            await space.reauthenticate(authenticate)
