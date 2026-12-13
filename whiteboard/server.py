"""aiohttp 服务端：静态页面、描述文件下载与 WebSocket 同步通道。"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, FrozenSet, Optional, Tuple

from aiohttp import web
from inksync import DefaultPolicy, FileStorage, Principal, Spaces, guard_middleware, mount, serve_sdk
from inksync.hub import Hub as CoreHub
from inksync import server as inksync_server
from inksync.server import MAX_WS_MESSAGE  # noqa: F401

from . import RELEASES_URL, __version__, doc_pages, ipadshell, models, netinfo, profile, resources
from .config import REMOTE_PERMISSIONS, Config
from .hub import SKETCH_ID, Hub, perms_of
from .store import BoardStore

log = logging.getLogger(__name__)

WEB_DIR = resources.web_dir()
MAX_THUMB_BYTES = 512 * 1024
# 一次录制几千条事件，一条一百来字节；给到 32 MB 足够长时间连续录
MAX_RECORDING_BYTES = 32 * 1024 * 1024
# recordings/ 里最多留几份、总共多大；超出时删掉最旧的
MAX_RECORDINGS = 50
MAX_RECORDINGS_BYTES = 256 * 1024 * 1024
MAX_DOC_BYTES = 256 * 1024 * 1024
# 同时最多渲染两页：渲染走线程池，再多也只是互相抢 CPU。
RENDER_LIMIT = 2
# /api/qr 的内容最长多少个字符：二维码里放的是白板的地址，用不着更长
MAX_QR_TEXT = 1024
QR_DARK = "#1C1C1E"

# aiohttp 的类型安全键，避免字符串键的命名冲突。
CONFIG_KEY: "web.AppKey[Config]" = web.AppKey("config")
HUB_KEY: "web.AppKey[Hub]" = web.AppKey("hub")
SPACES_KEY: "web.AppKey[Spaces]" = web.AppKey("spaces")
RENDER_KEY: "web.AppKey[asyncio.Semaphore]" = web.AppKey("render_lock")
# 文档板每页正文字号的缓存（键里带着原件的修改时间和页的对应关系）
TEXT_SIZE_KEY: "web.AppKey[dict]" = web.AppKey("text_sizes")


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


def permissions(request: web.Request) -> FrozenSet[str]:
    """这个请求被允许做哪几件事。

    本机全给；局域网上的别的设备默认什么都不给，只能写字——换白板、改设置、
    导出都走不通。判断看的是 TCP 对端地址，不是 ``?role=`` 或者握手里那个
    role：那两样客户端想填什么填什么。要放开哪一项，在 Mac 的白板设置里
    一项一项开，见 ``config.REMOTE_PERMISSIONS``。

    检查更新和选存储目录不在这里：它们走 pywebview 的本地接口，别的设备本来
    就够不着。
    """
    if netinfo.is_local_request(request):
        return frozenset(REMOTE_PERMISSIONS)
    config: Config = request.app[CONFIG_KEY]
    return frozenset(name for name, on in config.remote_permissions.items() if on)


def detect_role(user_agent: str, override: Optional[str] = None) -> str:
    """区分访问设备：Mac 端拿到完整 GUI，iPad 端只有书写界面。"""
    if override in ("mac", "ipad"):
        return override
    ua = (user_agent or "").lower()
    if "ipad" in ua or "iphone" in ua or "ipod" in ua:
        return "ipad"
    return "mac"


def authenticate(request: web.Request) -> Principal:
    """连接的身份：是否本机，以及四项权限（docs/protocol.md「权限」）。"""
    return Principal(
        id=None,
        local=netinfo.is_local_request(request),
        address=getattr(request, "remote", None) or "",
        attrs={"perms": permissions(request)},
    )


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


async def refresh_permissions(app: web.Application) -> None:
    """Mac 上改了其他设备的权限：已连接的设备立即按新设置生效，界面入口随之更新。"""
    hub: Hub = app[HUB_KEY]
    changed = await hub.core.reauthenticate(authenticate)
    await hub.send_perms(changed)
    for name, space in app[SPACES_KEY].hubs().items():
        if name:
            await space.reauthenticate(authenticate)


def require(request: web.Request, permission: str) -> None:
    if permission not in permissions(request):
        raise web.HTTPForbidden(text="这台设备没有这个权限")


# --------------------------------------------------------------------- 页面


async def handle_index(request: web.Request) -> web.Response:
    role = detect_role(request.headers.get("User-Agent", ""), request.query.get("role"))
    # Mac 上设了「iPad 首页」时，iPad（外壳或主屏图标）打开就进入那个应用。
    # 带 ?home=… 的地址不跳转，应用靠它回到白板。
    config: Config = request.app[CONFIG_KEY]
    home = config.ipad_home
    if role == "ipad" and home and "home" not in request.query and home in list_apps(config):
        raise web.HTTPFound(f"/apps/{home}/")
    # 界面按这份清单决定露出哪些管理入口；真正的拦截在服务端，这里只是别画出来。
    html = (WEB_DIR / "index.html").read_text("utf-8")
    html = html.replace("{{ROLE}}", role)
    html = html.replace("{{PERMS}}", " ".join(sorted(permissions(request))))
    # 每个客户端都要拿得到，所以写在页面上而不是放进 /api/info——那个要 manage 权限，
    # iPad 通常没有
    html = html.replace("{{BUILD}}", running_build())
    return web.Response(
        text=html,
        content_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


async def handle_profile(request: web.Request) -> web.Response:
    config: Config = request.app[CONFIG_KEY]
    host = request.query.get("host") or netinfo.local_hostname()
    url = f"http://{host}:{config.port}/"
    return web.Response(
        body=profile.build_profile(url),
        content_type="application/x-apple-aspen-config",
        headers={
            "Content-Disposition": 'attachment; filename="whiteboard.mobileconfig"',
            "Cache-Control": "no-store",
        },
    )


# ------------------------------------------------------------- iPad 外壳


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


async def handle_icon(request: web.Request) -> web.Response:
    return web.Response(body=profile.icon_png(180), content_type="image/png")


def running_build() -> str:
    """当前跑的是哪一份代码。

    打包之后的 app 不是 git 仓库，显示版本号——平时就是这一种；源码运行时从
    git 读分支名和短 commit。诊断面板上显示这一行，是因为截图里看不出跑的是
    哪个版本，对着一张图讨论问题，先得确定两边说的是同一份代码。
    """
    try:
        root = Path(__file__).resolve().parent.parent
        run = lambda *a: subprocess.run(a, cwd=root, capture_output=True, text=True, timeout=2).stdout.strip()
        branch = run("git", "rev-parse", "--abbrev-ref", "HEAD")
        commit = run("git", "rev-parse", "--short", "HEAD")
        if branch and commit:
            return f"{branch}@{commit}"
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("server.running_build：读不到 git 信息，显示版本号：%s", exc)
    return __version__


async def handle_info(request: web.Request) -> web.Response:
    require(request, "manage")
    config: Config = request.app[CONFIG_KEY]
    hub: Hub = request.app[HUB_KEY]
    return web.json_response(
        {
            "build": running_build(),
            "hostname": netinfo.local_hostname(),
            "port": config.port,
            "urls": netinfo.candidate_urls(config.port),
            "data_dir": str(config.data_dir),
            "current": hub.current_id,
            "clients": [{"id": c.id, "role": c.device, "since": c.connected_at} for c in hub.clients.values()],
        }
    )


async def _read_body(request: web.Request, limit: int) -> bytes:
    """按块读完请求体。``StreamReader.read(n)`` 只保证「至多 n 字节」，
    大文件必须自己循环，否则会读成半截。"""
    chunks = []
    total = 0
    while True:
        chunk = await request.content.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=total)
        chunks.append(chunk)
    return b"".join(chunks)


async def handle_debug(request: web.Request) -> web.Response:
    """诊断模式下客户端上报的卡顿数据，直接打到服务端日志里。

    iPad 上看不到开发者工具，这样用户把 Mac 终端里的输出贴出来就够定位了。
    """
    try:
        payload = await request.json()
    except (ValueError, TypeError):
        raise web.HTTPBadRequest()
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest()
    fields = {k: payload[k] for k in list(payload)[:20] if isinstance(k, str)}
    # 哪台设备报的：几台设备同时连着时，光看内容分不出是 iPad 还是 Mac 上的页面
    fields["from"] = request.remote or ""
    fields["ua"] = request.headers.get("User-Agent", "")[:160]
    log.warning("[诊断] %s", json.dumps(fields, ensure_ascii=False)[:1500])
    return web.json_response({"ok": True})


async def handle_recording(request: web.Request) -> web.Response:
    """iPad 上录下来的原始输入，存到 Mac 的数据目录里。

    和 /api/debug 一个道理：iPad 上够不着控制台也够不着文件系统，录像得有地方落。
    存成文件而不是打日志，是因为一次录制有几千条事件，日志装不下也没法回放。
    """
    body = await _read_body(request, MAX_RECORDING_BYTES)
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        raise web.HTTPBadRequest()
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise web.HTTPBadRequest()
    hub: Hub = request.app[HUB_KEY]
    folder = hub.store.data_dir / "recordings"
    folder.mkdir(parents=True, exist_ok=True)
    name = str(payload.get("name") or "")
    safe = "".join(ch for ch in name if ch.isalnum() or ch in "-_")[:40]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}{'-' + safe if safe else ''}.json"
    path.write_bytes(body)
    prune_recordings(folder)
    log.warning("[录制] %s，%d 条事件", path, len(payload["events"]))
    return web.json_response({"ok": True, "path": str(path), "events": len(payload["events"])})


def prune_recordings(folder: Path) -> None:
    """录像只留最近的一些：任何设备都能上传录像，不限的话可以把磁盘写满。"""
    files = sorted(folder.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
    total = 0
    for index, item in enumerate(files):
        total += item.stat().st_size
        # 最新的那一份（刚上传的）总是留着，哪怕它自己就超过了总大小
        if index > 0 and (index >= MAX_RECORDINGS or total > MAX_RECORDINGS_BYTES):
            item.unlink(missing_ok=True)


async def handle_boards(request: web.Request) -> web.Response:
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    payload = hub.boards_payload()
    return web.json_response({**payload, "current": hub.current_id})


_BLANK_THUMB = profile._png(3, 2, [bytearray(b"\xff" * 12) for _ in range(2)])


async def handle_thumb_get(request: web.Request) -> web.StreamResponse:
    require(request, "manage")  # 缩略图只有白板选择界面在用
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    path = hub.store.thumb_path(board_id)
    if not path.exists():
        thumb = await _doc_thumb(request.app, board_id)
        if thumb is not None:
            body, content_type = thumb
            return web.Response(body=body, content_type=content_type, headers={"Cache-Control": "no-cache"})
        # 还没生成缩略图的白板返回一张空白图，界面上就是一块空白板。
        return web.Response(body=_BLANK_THUMB, content_type="image/png", headers={"Cache-Control": "no-store"})
    return web.FileResponse(path, headers={"Cache-Control": "no-cache"})


async def _doc_thumb(app: web.Application, board_id: str):
    """文档板没有上传过缩略图时，直接拿原件首页当封面。"""
    from . import docs

    hub: Hub = app[HUB_KEY]
    meta = hub.store.get_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        return None
    path = hub.store.doc_path(board_id)
    if path is None:
        return None
    try:
        async with app[RENDER_KEY]:
            return await asyncio.to_thread(docs.render_page, path, 0, 420)
    except Exception as exc:  # noqa: BLE001 - 封面画不出来不影响选板
        log.warning("文档板封面渲染失败 %s：%s", board_id, exc)
        return None


async def handle_thumb_post(request: web.Request) -> web.Response:
    """Mac 端在切换 / 关闭白板时上传缩略图，用于无文字的白板选择界面。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    if not hub.core.exists(board_id):
        raise web.HTTPNotFound()
    if hub.core.is_transient(board_id):
        return web.json_response({"ok": True, "skipped": True})  # 速写板不存任何东西
    body = await _read_body(request, MAX_THUMB_BYTES)
    try:
        hub.store.save_thumb(board_id, body)
    except (ValueError, OSError) as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response({"ok": True})


# ------------------------------------------------------------- 嵌入与应用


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
    return web.FileResponse(WEB_DIR / "sketch.html", headers={"Cache-Control": "no-store"})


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


# ------------------------------------------------------------- 文档板（beta）


async def handle_doc_upload(request: web.Request) -> web.Response:
    """上传一份 PDF / 图片，新建文档板并切过去。"""
    require(request, "manage")  # 建板算管理操作
    hub: Hub = request.app[HUB_KEY]
    filename = request.query.get("name") or request.headers.get("X-Filename") or ""
    # 在某个文件夹里导入的原件，新建出来的文档板就落在那个文件夹里
    folder = models.sanitize_folder(request.query.get("folder"))
    body = await _read_body(request, MAX_DOC_BYTES)
    try:
        meta, total = await _create_doc(hub, body, filename, folder)
    except OpenFileError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    # total：原件一共有几页。比板上的页多，说明超过了上限只导入了前面的，页面据此提示
    return web.json_response({"board": meta, "total": total})


async def handle_doc_pages_change(request: web.Request) -> web.Response:
    """``POST /api/board/<id>/pages``：文档板插入或删除空白页。

    请求体 ``{"action": "insert-after" | "insert-before" | "delete", "page": 页码（从 0 起）}``。
    动的是白板的结构，和新建、整理白板一样要管理白板的权限。改好之后所有显示这块白板的
    设备收到整块白板。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError) as exc:
        raise web.HTTPBadRequest(text="请求不是 JSON") from exc
    action = body.get("action") if isinstance(body, dict) else None
    page = body.get("page") if isinstance(body, dict) else None
    if not isinstance(page, int) or isinstance(page, bool):
        raise web.HTTPBadRequest(text="page 必须是整数")
    try:
        meta = await hub.change_doc_pages(board_id, str(action), page)
    except doc_pages.PageError as exc:
        log.warning("server.handle_doc_pages_change：白板 %s %s 第 %s 页没做成：%s", board_id, action, page, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response({"board": meta})


async def handle_doc_stage(request: web.Request) -> web.Response:
    """``POST /api/doc/stage?name=…``：先暂存一份原件，回复页数和每页尺寸，给导入对话框选页。

    选好之后 ``POST /api/doc/stage/<id>`` 建板，取消就 ``DELETE``；一小时没动静自己丢掉。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    filename = request.query.get("name") or ""
    body = await _read_body(request, MAX_DOC_BYTES)
    from . import docs

    try:
        prepared = await asyncio.to_thread(hub.stage_doc, body, filename)
    except docs.DocError as exc:
        log.warning("server.handle_doc_stage：暂存 %s 失败：%s", filename, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 坏文件不该把服务端带崩
        log.exception("server.handle_doc_stage：暂存 %s 出错", filename)
        raise web.HTTPBadRequest(text="文件读不出来") from exc
    return web.json_response(staged_reply(prepared, filename))


def staged_reply(prepared: Dict[str, Any], filename: str) -> Dict[str, Any]:
    """暂存的回复：给导入对话框用的页数和每页尺寸。"""
    info = prepared["info"]
    return {
        "stage": prepared["id"],
        "name": info.get("name") or filename,
        "type": info["type"],
        "total": info["total"],
        "pages": info["pages"],
    }


async def stage_local_file(hub: Hub, path: Path) -> Dict[str, Any]:
    """Mac 上从访达交过来的 PDF：暂存起来，由页面弹出导入对话框选页。"""
    from . import docs

    try:
        body = await asyncio.to_thread(path.read_bytes)
        prepared = await asyncio.to_thread(hub.stage_doc, body, path.name)
    except OSError as exc:
        raise OpenFileError(f"文件打不开：{exc.strerror or exc}") from exc
    except docs.DocError as exc:
        raise OpenFileError(str(exc)) from exc
    if len(prepared["info"]["pages"]) <= 1:
        hub.drop_stage(prepared["id"])  # 只有一页不用选，调用方照旧直接建板
    return staged_reply(prepared, path.name)


async def handle_doc_stage_page(request: web.Request) -> web.Response:
    """``GET /api/doc/stage/<id>/<页码>?w=``：暂存原件的一页缩略图（JPEG）。"""
    require(request, "manage")
    from . import docs

    hub: Hub = request.app[HUB_KEY]
    stage_id = request.match_info["stage_id"]
    path = hub.store.staged_path(stage_id) if stage_id in hub.staged else None
    if path is None:
        raise web.HTTPNotFound(text="暂存的文件已经过期")
    try:
        index = int(request.match_info["index"])
        width = max(80, min(int(request.query.get("w", "240")), 800))
    except ValueError as exc:
        raise web.HTTPBadRequest(text="页码不对") from exc
    try:
        async with request.app[RENDER_KEY]:
            body, content_type = await asyncio.to_thread(docs.render_page, path, index, width)
    except docs.DocError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc
    return web.Response(body=body, content_type=content_type, headers={"Cache-Control": "private, max-age=3600"})


async def handle_doc_stage_create(request: web.Request) -> web.Response:
    """``POST /api/doc/stage/<id>``：用暂存的原件建文档板。

    请求体 ``{"pages": [原件页码…], "blanks": 每页后面加空白页, "folder": 文件夹}``，页码从 0 起。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    stage_id = request.match_info["stage_id"]
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError) as exc:
        raise web.HTTPBadRequest(text="请求不是 JSON") from exc
    if not isinstance(body, dict) or not isinstance(body.get("pages"), list):
        raise web.HTTPBadRequest(text="pages 必须是页码列表")
    folder = models.sanitize_folder(body.get("folder"))
    try:
        meta = await hub.create_from_stage(stage_id, body["pages"], blanks=body.get("blanks") is True, folder=folder)
    except doc_pages.PageError as exc:
        log.warning("server.handle_doc_stage_create：暂存 %s 建板没做成：%s", stage_id, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    await hub.broadcast_switch()
    return web.json_response({"board": meta})


async def handle_doc_stage_drop(request: web.Request) -> web.Response:
    """``DELETE /api/doc/stage/<id>``：导入对话框点了取消，暂存的原件删掉。"""
    require(request, "manage")
    hub: Hub = request.app[HUB_KEY]
    hub.drop_stage(request.match_info["stage_id"])
    return web.json_response({"ok": True})


class OpenFileError(Exception):
    """文件打不开或不能建板。消息写进日志和接口的回复；界面上只说打不开哪个文件（docs/ui-text.md）。"""


async def _create_doc(hub: Hub, body: bytes, filename: str, folder: str) -> Tuple[Dict[str, Any], int]:
    """由一份 PDF / 图片新建文档板，放进 ``folder``（存在的话），并让所有设备切过去。

    返回新板的元数据和原件一共的页数。
    """
    from . import docs

    try:
        # 读 PDF 可能要好一会儿，放到工作线程；建板要改索引和 hub 的状态，
        # 必须回到事件循环上做，否则会和自动保存、别的连接同时改同一份数据
        prepared = await asyncio.to_thread(hub.store.prepare_doc, body, filename)
        meta = await hub.add_doc(prepared, folder)
    except docs.DocError as exc:
        log.warning("导入文档失败：%s", exc)
        raise OpenFileError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 坏文件不该把服务端带崩
        log.exception("导入文档出错")
        raise OpenFileError("文件读不出来") from exc
    await hub.broadcast_switch()
    return meta, int(prepared["info"].get("total") or len(prepared["info"]["pages"]))


async def _file_and_switch(hub: Hub, meta: Dict[str, Any], folder: str) -> Dict[str, Any]:
    if folder and folder in hub.store.folders():
        await hub.move_board(meta["id"], folder)
        meta = hub.core.board_meta(meta["id"]) or meta
    await hub.broadcast_switch()
    return meta


async def open_local_file(hub: Hub, path: Path, folder: str = "") -> Dict[str, Any]:
    """Mac 上用「打开方式」或双击打开的本地文件。

    * PDF / 图片：新建文档板，和拖进窗口相同；
    * 本存储目录里的 ``.wbz``：切到那块白板；
    * 其他 ``.wbz``（例如备份）：复制成一块新白板。

    新建的白板放进 ``folder``。出错时抛 :class:`OpenFileError`。
    """
    from . import docs

    folder = models.sanitize_folder(folder)
    suffix = path.suffix.lower()
    if suffix in docs.SUFFIXES:
        try:
            size = path.stat().st_size
            if size > MAX_DOC_BYTES:
                raise OpenFileError(f"文件太大（上限 {MAX_DOC_BYTES // (1024 * 1024)} MB）")
            body = await asyncio.to_thread(path.read_bytes)
        except OSError as exc:
            raise OpenFileError(f"文件打不开：{exc.strerror or exc}") from exc
        meta, _total = await _create_doc(hub, body, path.name, folder)
        return meta
    if suffix == ".wbz":
        own = hub.store.board_id_of(path)
        if own is not None:
            # 回收站里那块：打开它就是要用它，先恢复
            await hub.restore_board(own)
            if not await hub.select_board(own):
                await hub.broadcast_switch()
            return hub.core.board_meta(own) or {}
        try:
            meta = await hub.import_board_file(path)
        except ValueError as exc:  # BoardFileError
            log.warning("导入白板文件失败：%s", exc)
            raise OpenFileError(str(exc)) from exc
        return await _file_and_switch(hub, meta, folder)
    raise OpenFileError(f"不支持的文件类型：{suffix or '无扩展名'}")


async def handle_doc_text_sizes(request: web.Request) -> web.Response:
    """``GET /api/doc/<id>/text-sizes``：文档板每一页正文的字号，新文字框照它定默认字号。

    回复 ``{"sizes": [每页的字号或 null]}``，顺序是白板上的页（空白页是 null）。原件不会变，
    算一次记在内存里。量不出来不是错：那一页回 null，前端按缩放定字号。"""
    from . import docs

    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    if board_id != hub.current_id:
        require(request, "manage")
    meta = hub.store.get_meta(board_id)
    doc = models.doc_of(meta) if meta else None
    if doc is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    src = doc.get("src") or list(range(len(doc["pages"])))
    cache = request.app[TEXT_SIZE_KEY]
    key = (board_id, str(path), path.stat().st_mtime, tuple(src))
    if key not in cache:
        try:
            async with request.app[RENDER_KEY]:
                cache[key] = await asyncio.to_thread(docs.page_text_sizes, path, src)
        except Exception:  # noqa: BLE001 - 量不出来不影响写字：每页都按 null 回
            log.exception("server.handle_doc_text_sizes：白板 %s 量正文字号失败", board_id)
            cache[key] = [None] * len(src)
    return web.json_response({"sizes": cache[key]})


async def handle_doc_page(request: web.Request) -> web.StreamResponse:
    """渲染文档板的某一页。原件不会变，所以可以长期缓存。"""
    from . import docs

    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    # 只能写字的设备只看得到正在用的那块白板的页面；别的文档板要「管理白板」权限
    if board_id != hub.current_id:
        require(request, "manage")
    meta = hub.store.get_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    try:
        index = int(request.match_info["index"])
        width = int(request.query.get("w", "1200"))
    except ValueError:
        raise web.HTTPBadRequest()

    width = max(docs.MIN_RENDER_WIDTH, min(docs.MAX_RENDER_WIDTH, width))
    etag = f'"{board_id}-{index}-{width}"'
    if request.headers.get("If-None-Match") == etag:
        return web.Response(status=304, headers={"ETag": etag})

    try:
        async with request.app[RENDER_KEY]:
            body, content_type = await asyncio.to_thread(docs.render_page, path, index, width)
    except docs.DocError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("渲染文档页失败")
        raise web.HTTPInternalServerError(text="渲染失败") from exc
    return web.Response(
        body=body,
        content_type=content_type,
        headers={"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable"},
    )


async def handle_doc_export(request: web.Request) -> web.StreamResponse:
    """把笔迹合进原件导出；PDF 走矢量叠加，图片按原分辨率栅格化。

    带 ``?format=`` 时是分页导出（:func:`handle_page_export`），任何白板都可以。
    """
    from . import docs

    require(request, "export")  # 导出能把任意一块白板整份取走
    if "format" in request.query:
        return await handle_page_export(request)
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    meta = hub.core.board_meta(board_id)
    if not meta or models.doc_of(meta) is None:
        raise web.HTTPNotFound()
    path = hub.store.doc_path(board_id)
    if path is None:
        raise web.HTTPNotFound(text="原件已丢失")

    strokes = await hub.strokes_of(board_id)
    name = docs.default_export_name(meta)
    if "src" in models.doc_of(meta):
        # 选过页或加过空白页的文档板：白板上的页和原件对不上，按白板上的页导出 PDF
        from . import export as exporter

        try:
            result = await asyncio.to_thread(exporter.export, meta, strokes, exporter.Options(format="pdf"), path)
        except docs.DocError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        name = str(Path(name).with_suffix(".pdf"))
        quoted = urllib.parse.quote(name)
        log.info("导出文档板 %s：%d 笔，%.1f KB", board_id, len(strokes), len(result.body) / 1024)
        return web.Response(
            body=result.body,
            content_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}", "Cache-Control": "no-store"},
        )
    out_dir = Path(tempfile.mkdtemp(prefix="whiteboard-export-"))
    out = out_dir / name
    try:
        await asyncio.to_thread(docs.export, path, strokes, out)
        body = out.read_bytes()
    except docs.DocError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("导出文档失败")
        raise web.HTTPInternalServerError(text="导出失败") from exc
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)

    quoted = urllib.parse.quote(name)
    log.info("导出文档板 %s：%d 笔，%.1f KB", board_id, len(strokes), len(body) / 1024)
    return web.Response(
        body=body,
        content_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Cache-Control": "no-store",
        },
    )


async def _export_source(request: web.Request):
    """导出要用的 ``(白板 id, 元数据, 笔画)``；白板不存在时 404。"""
    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    meta = hub.core.board_meta(board_id)
    if not meta:
        raise web.HTTPNotFound()
    return board_id, meta, await hub.strokes_of(board_id)


async def handle_export_pages(request: web.Request) -> web.Response:
    """``GET /api/export/{board}/pages?paper=a4``：自动分页的页框，给导出对话框预览用。"""
    from . import pagination

    require(request, "export")
    board_id, meta, strokes = await _export_source(request)
    paper = request.query.get("paper") or pagination.DEFAULT_PAPER
    try:
        # 「跟随内容」没有统一的纸张：每页的纸在页框里
        size = None if pagination.is_content_paper(paper) else pagination.paper_size(paper)
        pages = await asyncio.to_thread(pagination.auto_pages, meta, strokes, paper)
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    # 「整块」导出的那一页；文档板导出的总是原件的页，没有整块
    whole = None if models.doc_of(meta) is not None else pagination.whole_page(meta, strokes)
    return web.json_response(
        {
            "board": board_id,
            "kind": models.kind_of(meta),
            "paper": [size[0], size[1]] if size else pagination.CONTENT_PAPER,
            "margin": pagination.MARGIN,
            "pages": pages,
            "whole": whole,
        },
        headers={"Cache-Control": "no-store"},
    )


async def handle_page_export(request: web.Request) -> web.StreamResponse:
    """分页导出：选中的页导出成 PDF、PNG 压缩包或单张 PNG（``whiteboard/export.py``）。

    POST 的请求体是 JSON（可以带自己调整过的页框）；GET 用查询参数，页框只能自动分
    或整块一页。``format=wbz`` 下载白板文件本身（:func:`_raw_board_file`）。
    """
    from . import docs, export

    require(request, "export")
    try:
        if request.method == "POST":
            try:
                raw = await request.json()
            except ValueError as exc:
                raise export.ExportError("the request body must be JSON") from exc
            options = export.parse_options(raw)
        else:
            options = export.options_from_query(request.query)
    except export.ExportError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    if options.format == export.RAW_FORMAT:
        return await _raw_board_file(request)

    board_id, meta, strokes = await _export_source(request)
    hub: Hub = request.app[HUB_KEY]
    path = hub.store.doc_path(board_id) if models.doc_of(meta) is not None else None
    if models.doc_of(meta) is not None and path is None:
        raise web.HTTPNotFound(text="原件已丢失")
    try:
        body, content_type, name, dpi = await asyncio.to_thread(export.export, meta, strokes, options, path)
    except export.ExportError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except docs.DocError as exc:
        log.warning("分页导出 %s 失败：%s", board_id, exc)
        raise web.HTTPBadRequest(text=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("分页导出 %s 出错", board_id)
        raise web.HTTPInternalServerError(text="导出失败") from exc

    log.info("分页导出 %s：%s，%d 笔，%.1f KB", board_id, options.format, len(strokes), len(body) / 1024)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}",
        "Cache-Control": "no-store",
    }
    if dpi is not None:
        # PNG 实际的清晰度：超过单页像素上限时比要的低，界面可以据此提示
        headers["X-Export-Dpi"] = f"{dpi:g}"
    return web.Response(body=body, content_type=content_type, headers=headers)


async def _raw_board_file(request: web.Request) -> web.Response:
    """``format=wbz``：白板文件本身，给开发者复现问题用。

    先把内存里的改动存盘（``Hub.flush``，和自动保存、退出时走同一条路），再原样读文件，
    所以下载到的就是此刻的白板。读不全而锁住的白板不会被存盘覆盖，下载到的是磁盘上
    那份原文件。速写板不存盘，没有文件。文档板只有 ``.wbz``，原件不在里面：要在别处
    打开，得把原件放进旁边的 ``docs/``（见 README「从访达打开文件」）。
    """
    from . import export

    hub: Hub = request.app[HUB_KEY]
    board_id = request.match_info["board_id"]
    meta = hub.core.board_meta(board_id)
    if not meta:
        raise web.HTTPNotFound()
    if hub.core.is_transient(board_id):
        raise web.HTTPNotFound(text="临时白板不存盘，没有白板文件")
    await hub.core.flush()
    path = hub.store.core.board_path(board_id)
    try:
        body = await asyncio.to_thread(path.read_bytes)
    except FileNotFoundError as exc:
        log.warning("server._raw_board_file：白板 %s 没有文件 %s", board_id, path)
        raise web.HTTPNotFound(text="白板文件不存在") from exc
    except OSError as exc:
        log.error("server._raw_board_file：读白板 %s 的文件失败：%s", board_id, exc)
        raise web.HTTPInternalServerError(text="白板文件读不出来") from exc
    name = export.raw_name(meta)
    log.info("下载白板文件 %s：%.1f KB", board_id, len(body) / 1024)
    return web.Response(
        body=body,
        content_type=export.CONTENT_TYPES[export.RAW_FORMAT],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}",
            "Cache-Control": "no-store",
        },
    )


# --------------------------------------------------------------------- 应用


@web.middleware
async def revalidate_static(request: web.Request, handler):
    """前端文件必须每次回源确认。

    否则 Safari 会按启发式规则把 js / css 缓存住，Mac 上更新了代码，
    iPad 的主屏图标点开还是旧的。局域网里多一次 304 的开销可以忽略。
    """
    response = await handler(request)
    if request.path.startswith(("/static/", "/apps/")):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def create_app(config: Config, store: Optional[BoardStore] = None) -> web.Application:
    store = store or BoardStore(config.data_dir)
    app = web.Application(
        client_max_size=MAX_THUMB_BYTES + 4096,
        # 先挡住浏览器里其他网页发来的请求：本机来的请求有全部权限（见 inksync.guard）
        middlewares=[guard_middleware(allowed_hosts=config.allowed_hosts), revalidate_static],
    )
    app[CONFIG_KEY] = config
    # 前端据构建号判断页面是不是旧的（服务端升级之后 iPad 上还开着的页面会重新载入）
    inksync_server.BUILD = running_build()
    hub = Hub(store)
    app[HUB_KEY] = hub
    app[RENDER_KEY] = asyncio.Semaphore(RENDER_LIMIT)
    app[TEXT_SIZE_KEY] = {}

    app.router.add_get("/", handle_index)
    # authenticate 每次按名字取，而不是在这里存下函数本身：测试会替换 permissions
    spaces = mount(
        app,
        Spaces(space_factory(config, hub)),
        path="/ws",
        authenticate=lambda request: authenticate(request),
        info=server_info,
    )
    app[SPACES_KEY] = spaces
    app.router.add_get("/profile.mobileconfig", handle_profile)
    app.router.add_get("/icon.png", handle_icon)
    app.router.add_get("/api/qr", handle_qr)
    app.router.add_get("/ipad", handle_ipad_page)
    app.router.add_get("/ipad/version", handle_ipad_version)
    app.router.add_get(f"/ipad/{ipadshell.IPA_NAME}", handle_ipad_ipa)
    app.router.add_get("/api/info", handle_info)
    app.router.add_get("/api/boards", handle_boards)
    app.router.add_post("/api/debug", handle_debug)
    app.router.add_post("/api/recording", handle_recording)
    app.router.add_get("/api/thumb/{board_id}", handle_thumb_get)
    app.router.add_post("/api/thumb/{board_id}", handle_thumb_post)
    app.router.add_post("/api/doc", handle_doc_upload)
    app.router.add_post("/api/board/{board_id}/pages", handle_doc_pages_change)
    app.router.add_post("/api/doc/stage", handle_doc_stage)
    app.router.add_get("/api/doc/stage/{stage_id}/{index}", handle_doc_stage_page)
    app.router.add_post("/api/doc/stage/{stage_id}", handle_doc_stage_create)
    app.router.add_delete("/api/doc/stage/{stage_id}", handle_doc_stage_drop)
    app.router.add_get("/api/doc/{board_id}/text-sizes", handle_doc_text_sizes)
    app.router.add_get("/api/doc/{board_id}/{index}", handle_doc_page)
    app.router.add_get("/api/export/{board_id}", handle_doc_export)
    app.router.add_post("/api/export/{board_id}", handle_page_export)
    app.router.add_get("/api/export/{board_id}/pages", handle_export_pages)
    app.router.add_get("/sdk/inkpad.js", handle_sdk)
    app.router.add_get("/api/apps", handle_apps)
    app.router.add_get("/sketch", handle_sketch_page)
    app.router.add_post("/api/sketch", handle_sketch_start)
    app.router.add_delete("/api/sketch", handle_sketch_end)
    app.router.add_get("/api/spaces/{name}/boards", handle_space_boards)
    app.router.add_get("/apps/{name}", handle_app_file)
    app.router.add_get("/apps/{name}/{tail:.*}", handle_app_file)
    app.router.add_static("/static/", WEB_DIR / "static", name="static")
    serve_sdk(app, prefix="/inksync/")

    async def _on_startup(_app: web.Application) -> None:
        spaces.get("")  # 用户空间一直开着
        hub.start_maintenance()  # 回收站：启动时清理一次过期的，之后每小时一次

    async def _on_cleanup(_app: web.Application) -> None:
        await hub.stop_maintenance()

    app.on_startup.append(_on_startup)
    app.on_cleanup.append(_on_cleanup)
    return app
