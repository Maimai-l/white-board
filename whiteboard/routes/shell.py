"""把 iPad 连上来：外壳的安装页、版本接口、IPA 下载，和 Mac 上「连接 iPad」的二维码。"""

from __future__ import annotations

import io

from aiohttp import web

from .. import RELEASES_URL, ipadshell, netinfo
from ..config import Config
from .common import CONFIG_KEY, log

# /api/qr 的内容最长多少个字符：二维码里放的是白板的地址，用不着更长
MAX_QR_TEXT = 1024
QR_DARK = "#1C1C1E"


def _shell_host(request: web.Request) -> str:
    """安装页上写的主机名，取值与描述文件相同。"""
    return request.query.get("host") or netinfo.local_hostname()


async def handle_ipad_page(request: web.Request) -> web.Response:
    """外壳的安装页：安装外壳，或者把这台 Mac 的地址交给已经装好的外壳。"""
    config: Config = request.app[CONFIG_KEY]
    page = ipadshell.install_page(_shell_host(request), config.port, RELEASES_URL)
    return web.Response(text=page, content_type="text/html", headers={"Cache-Control": "no-store"})


async def handle_ipad_version(request: web.Request) -> web.Response:
    """外壳每次启动和回到前台时来问：Mac 上带的外壳是哪个版本、自己要不要更新。"""
    info = ipadshell.answer_shell(request.headers.get("User-Agent", ""), dict(request.query))
    return web.json_response(info, headers={"Cache-Control": "no-store"})


async def handle_ipad_ipa(request: web.Request) -> web.StreamResponse:
    path = ipadshell.ipa_path()
    if path is None:
        raise web.HTTPNotFound(text="这个版本没有附带外壳")
    return web.FileResponse(
        path,
        headers={
            "Content-Type": "application/octet-stream",
            "Content-Disposition": f'attachment; filename="{ipadshell.IPA_NAME}"',
            "Cache-Control": "no-store",
        },
    )


async def handle_qr(request: web.Request) -> web.Response:
    """``/api/qr?text=…``：二维码的 SVG，给 Mac 上「连接 iPad」的弹窗用。

    纠错级别 M，四周留 2 个模块的空白，深色模块 #1C1C1E，背景透明。SVG 只有 viewBox、
    没有宽高，大小由页面的 CSS 决定。"""
    import segno  # 局部导入：只有这个接口用到

    text = request.query.get("text", "")
    if not text or len(text) > MAX_QR_TEXT:
        raise web.HTTPBadRequest(text=f"text 必须是 1–{MAX_QR_TEXT} 个字符")
    try:
        code = segno.make(text, error="m", micro=False, boost_error=False)
    except segno.DataOverflowError as exc:
        log.warning("server.handle_qr：内容放不进二维码（%d 个字符）：%s", len(text), exc)
        raise web.HTTPBadRequest(text="内容太长，放不进二维码") from exc
    buffer = io.BytesIO()
    code.save(buffer, kind="svg", border=2, dark=QR_DARK, light=None, omitsize=True, xmldecl=False)
    return web.Response(body=buffer.getvalue(), content_type="image/svg+xml", headers={"Cache-Control": "no-cache"})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/qr", handle_qr)
    app.router.add_get("/ipad", handle_ipad_page)
    app.router.add_get("/ipad/version", handle_ipad_version)
    app.router.add_get(f"/ipad/{ipadshell.IPA_NAME}", handle_ipad_ipa)
