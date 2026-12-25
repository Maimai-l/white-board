"""诊断：跑的是哪一份代码、服务端的状态、页面报来的诊断和录像。"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Callable

from aiohttp import web

from .. import __version__, netinfo
from ..config import Config
from ..hub import Hub
from .access import require
from .common import CONFIG_KEY, HUB_KEY, log, read_body
from .interface import WEB_KEY

# 一次录制几千条事件，一条一百来字节；给到 32 MB 足够长时间连续录
MAX_RECORDING_BYTES = 32 * 1024 * 1024

# 录像存好之后怎么清理旧的，由 server.create_app 放进 app（留多少在 server.py 里定）
PRUNE_KEY: "web.AppKey[Callable[[Path], None]]" = web.AppKey("prune_recordings")


def running_build() -> str:
    """当前跑的是哪一份代码。

    打包之后的 app 不是 git 仓库，显示版本号——平时就是这一种；源码运行时从
    git 读分支名和短 commit。诊断面板上显示这一行，是因为截图里看不出跑的是
    哪个版本，对着一张图讨论问题，先得确定两边说的是同一份代码。
    """
    try:
        root = Path(__file__).resolve().parents[2]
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
            "build": request.app[WEB_KEY].build,
            "hostname": netinfo.local_hostname(),
            "port": config.port,
            "urls": netinfo.candidate_urls(config.port),
            "data_dir": str(config.data_dir),
            "current": hub.current_id,
            "clients": [{"id": c.id, "role": c.device, "since": c.connected_at} for c in hub.clients.values()],
        }
    )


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
    body = await read_body(request, MAX_RECORDING_BYTES)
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
    request.app[PRUNE_KEY](folder)
    log.warning("[录制] %s，%d 条事件", path, len(payload["events"]))
    return web.json_response({"ok": True, "path": str(path), "events": len(payload["events"])})


def prune_recordings(folder: Path, keep: int, max_bytes: int) -> None:
    """录像只留最近的一些：任何设备都能上传录像，不限的话可以把磁盘写满。"""
    files = sorted(folder.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
    total = 0
    for index, item in enumerate(files):
        total += item.stat().st_size
        # 最新的那一份（刚上传的）总是留着，哪怕它自己就超过了总大小
        if index > 0 and (index >= keep or total > max_bytes):
            item.unlink(missing_ok=True)


def setup(app: web.Application) -> None:
    app.router.add_get("/api/info", handle_info)
    app.router.add_post("/api/debug", handle_debug)
    app.router.add_post("/api/recording", handle_recording)
