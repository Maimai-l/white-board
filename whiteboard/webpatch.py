"""从网上取界面补丁（docs/backlog/045-web-hotfix.md）：不用等下一个版本、不用重新打开应用，界面上的问题就修好了。

补丁是正式版 GitHub Release 的附件，每个版本取自己的::

    releases/download/v1.3.6/web-patch.json                     最新的是第几个、叫什么、多大、SHA-256
    releases/download/v1.3.6/web-1.3.6-p3-0a1b2c3d.zip          界面包，名字不重复

``web-patch.json`` 换得掉，每次取都是新的（没有缓存，2026-12-25 量过）；没有补丁时是 404，平常就是这样。它没有签名：被人
改了最多是取不到，或者取下来的包装不上。能不能装由 ``webbundle.WebFiles.install`` 说了算，签名和每个文件都在那里核对。

应用开着时每分钟问一次。断网、出错时照常用手上这份，问得慢一点，好了再回到每分钟一次。请求里只有版本号，没有别的。
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import re
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import CancelledError
from concurrent.futures import TimeoutError as StillWaiting
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from . import RELEASES_URL, __channel__, __version__, resources, websign
from .webbundle import BundleError, NotWritten

log = logging.getLogger(__name__)

LIST = "web-patch.json"
FORMAT = 1
SITE = f"{RELEASES_URL}/download/v{__version__}"
AGENT = "whiteboard"  # 不写版本、系统、设备
# 刚打开时先等一等，让出启动；平时多久问一次；一直出错时最多隔多久（秒）
FIRST, EVERY, SLOWEST = 5.0, 60.0, 300.0
# 这么久一个字节也没有就算断了；清单、包各自最多花多久（秒）、多大。界面现在压缩以后不到 1 MB
SILENT, LIST_TIME, PACK_TIME = 15.0, 30.0, 300.0
MAX_LIST, MAX_PACK = 16 * 1024, 32 * 1024 * 1024
_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.zip")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class Failed(Exception):
    """这一次没有取到，过一会儿再试。"""


@dataclass(frozen=True)
class Patch:
    """``web-patch.json`` 里写的。"""

    patch: int
    file: str
    sha256: str
    size: int

    @classmethod
    def parse(cls, data: bytes, version: str) -> "Patch":
        try:
            raw = json.loads(data)
            found = cls(raw["patch"], raw["file"], raw["sha256"], raw["size"])
            good = (
                raw["format"] == FORMAT
                and raw["app"] == version
                and type(found.patch) is int
                and type(found.size) is int
                and 0 < found.size <= MAX_PACK
                and _FILE.fullmatch(found.file)
                and _SHA256.fullmatch(found.sha256)
            )
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise Failed(f"看不懂 {LIST}：{exc!r}") from exc
        if not good:
            raise Failed(f"{LIST} 不对：{data[:200]!r}")
        return found


def supported() -> bool:
    """这个构建取不取补丁：只有正式版、打包的应用取。验不了签名的取来也装不上，不取。"""
    if not resources.is_frozen() or __channel__ != "stable":
        return False
    problem = websign.problem()
    if problem:
        log.error("webpatch.supported：不取界面补丁，验不了签名：%s", problem)
    return not problem


def _opener() -> urllib.request.OpenerDirector:
    """打包后的 Python 找不到系统的根证书，用 certifi 的。代理照系统设置的走。"""
    import certifi

    context = ssl.create_default_context(cafile=certifi.where())
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))
    opener.addheaders = [("User-Agent", AGENT)]
    return opener


class Patches:
    """一个线程，隔一会儿看一次有没有新的补丁，有就取来装上。

    ``server()`` 是现在用着的服务端（换存储目录时会换）；``wanted()`` 是用户让不让取，每次都问。"""

    def __init__(
        self,
        server: Callable[[], Any],
        wanted: Callable[[], bool],
        site: str = SITE,
        version: str = __version__,
        first: float = FIRST,
        every: float = EVERY,
    ):
        self._server = server
        self._wanted = wanted
        self._site = site
        self._version = version
        self._first, self._every = first, every
        self._closed = threading.Event()
        self._useless: Optional[Patch] = None  # 取来装不上的，换了新的之前不再取
        self._failing = False
        self._open: Optional[urllib.request.OpenerDirector] = None

    def start(self) -> None:
        threading.Thread(target=self._run, name="web-patches", daemon=True).start()

    def stop(self) -> None:
        """不等它：手上那次取完就停。"""
        self._closed.set()

    def _run(self) -> None:
        wait = self._first
        while not self._closed.wait(wait):
            wait = self._again(wait)

    def _again(self, waited: float) -> float:
        """看一次，返回隔多久再看。"""
        try:
            self._look()
        except Exception as exc:  # noqa: BLE001 - 不管什么原因，照常用手上这份，过一会儿再看
            # 断网时一直是这样，只在开始时记一次
            log.log(
                logging.DEBUG if self._failing else logging.WARNING,
                "webpatch：没有取到界面补丁，过一会儿再试：%s",
                exc,
                exc_info=not isinstance(exc, Failed),
            )
            self._failing = True
            return min(max(waited, self._every) * 2, max(SLOWEST, self._every))
        if self._failing:
            log.info("webpatch：又能取界面补丁了")
        self._failing = False
        return self._every

    def _look(self) -> None:
        if not self._wanted():
            return
        data = self._get(LIST, MAX_LIST, LIST_TIME)
        if data is None:  # 没有补丁，平时就是这样
            return
        found = Patch.parse(data, self._version)
        if found == self._useless:
            return
        server = self._server()
        refused = server.refuses_interface(found.patch)
        if refused:
            log.debug("webpatch：%s", refused)
            return
        pack = self._get(found.file, found.size, PACK_TIME)
        if pack is None or len(pack) < found.size:  # 正在换附件，或者传到一半断了
            raise Failed(f"{found.file} 没有取全")
        if hashlib.sha256(pack).hexdigest() != found.sha256:
            log.error("webpatch：%s 和 %s 里写的 SHA-256 对不上，不装", found.file, LIST)
            self._useless = found
            return
        log.info("webpatch：取到第 %s 个界面补丁（%s）", found.patch, found.file)
        self._install(server, found, pack)

    def _install(self, server: Any, found: Patch, pack: bytes) -> None:
        try:
            with tempfile.TemporaryDirectory(prefix="whiteboard-") as folder:
                path = Path(folder) / "web.zip"
                path.write_bytes(pack)
                server.install_interface(path)
        except (CancelledError, StillWaiting, RuntimeError) as exc:  # 正在换存储目录、正在退出
            raise Failed(f"服务端没有装上：{exc!r}") from exc
        except (NotWritten, OSError) as exc:
            raise Failed(f"磁盘写不下：{exc}") from exc
        except BundleError:  # 忽略：原因 install 记过了
            self._useless = found

    def _get(self, name: str, limit: int, seconds: float) -> Optional[bytes]:
        """取一个附件，没有这个附件是 None。最多 ``limit`` 字节、``seconds`` 秒。"""
        if self._open is None:
            self._open = _opener()
        deadline = time.monotonic() + seconds
        parts, size = [], 0
        try:
            with self._open.open(f"{self._site}/{name}", timeout=SILENT) as response:
                # read1 有多少给多少：一点一点慢慢来的，也看得到时间到了
                while part := response.read1(64 * 1024):
                    parts.append(part)
                    size += len(part)
                    if size > limit:
                        raise Failed(f"{name} 比说好的大")
                    if time.monotonic() > deadline:
                        raise Failed(f"{name} {seconds:.0f} 秒还没有取完")
                    if self._closed.is_set():
                        raise Failed("应用正在退出")
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 404:
                return None
            raise Failed(f"{name}：HTTP {exc.code}") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise Failed(f"{name}：{exc!r}") from exc
        return b"".join(parts)
