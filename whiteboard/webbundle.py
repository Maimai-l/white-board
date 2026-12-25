"""界面包：不重装应用就能换一份界面，坏了退回去（docs/backlog/045-web-hotfix.md）。

界面是两个目录：``whiteboard/web`` 和 ``packages/inksync/inksync/web``。界面包是这两处的全部文件，加一份写着基于哪个
版本、第几个补丁、每个文件 SHA-256 的清单。平时没有界面包，用的就是应用自带的（出厂的）文件。

::

    <配置目录>/web-bundles/
      state.json        用着哪一份、上一份是哪份、哪些不再用
      3/                第 3 个补丁，解开、核对过的
        manifest.json     清单，manifest.sig 是它的签名（websign.py）
        manifest.sig
        whiteboard/web/…
        packages/inksync/inksync/web/…

- **写完整了才换**：先写进临时目录，核对、落盘以后改名，最后才改 ``state.json``。断在哪一步，下次打开用的都是旧的那份。
- **每次启动都重新核对签名和每个文件**，对不上就用上一份，上一份也不行就用出厂的。
- ``state.json`` 里的版本和应用的不一样（升级过、降级过），整个目录作废。
- **哪里出了意外都退回出厂文件**：这里的错误只记日志，不能让白板打不开。没有这个目录时，启动只多看一眼它在不在。

安装只有 :meth:`WebFiles.install` 这一个入口，从网上取的也走它（webpatch.py）。换上、退回都在事件循环上一步完成，两个目录和构建号总是同一份的。
"打不开"怎么分辨见 webwatch.py。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, FrozenSet, Iterator, List, Optional, Tuple

from inksync import server as inksync_server

from . import __version__, resources

log = logging.getLogger(__name__)

FORMAT = 1
FOLDER, STATE, MANIFEST = "web-bundles", "state.json", "manifest.json"
SIGNATURE = "manifest.sig"
APP_WEB, SDK_WEB = "whiteboard/web/", "packages/inksync/inksync/web/"
# 少了这几个页面肯定打不开，不用等换上去才知道
INDEX = f"{APP_WEB}index.html"
ESSENTIAL = (INDEX, f"{APP_WEB}sketch.html", f"{APP_WEB}static/js/app.js", f"{SDK_WEB}pad.js", f"{SDK_WEB}inkpad.js")
SUFFIXES = frozenset({".html", ".js", ".css", ".json", ".svg", ".png", ".woff2", ".md", ".txt"})
# 每一段都以字母、数字开头或下划线开头：没有 ``..``、隐藏文件、反斜杠，也没有大小写之外认不清的字
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+")
_SHA256 = re.compile(r"[0-9a-f]{64}")
# 界面现在是九十几个文件、2 MB：远超过的不是界面包
MAX_FILES, MAX_BYTES, MAX_MANIFEST = 2000, 64 * 1024 * 1024, 1024 * 1024
# 换上之前等正在打开的页面把文件取完：这么久没有人取文件，最多等这么久（秒）
QUIET, QUIET_LIMIT = 0.5, 3.0
# 换了界面，Mac 的窗口怎么办：好的页面自己会换，换之前等用户做完手上的事，所以能不碰就不碰
LEAVE = "leave"  # 不碰
IF_STUCK = "if-stuck"  # 卡死了才重新载入：别的设备上打不开而退回时，窗口可能正卡着
RELOAD = "reload"  # 直接重新载入：窗口里的打不开，或者用户要的，页面可能坏得自己不会换


# 核对签名：``(manifest.json 的原字节, manifest.sig 的内容或 None)``，不对就抛 BundleError
Verify = Callable[[bytes, Optional[bytes]], None]


class BundleError(ValueError):
    """这份界面包不能用，原因写进日志。"""


class NotWritten(BundleError):
    """包是好的，盘上写不下（磁盘满了、只读），过一会儿可以再试。"""


@dataclass(frozen=True)
class Bundle:
    patch: int
    folder: Path
    files: FrozenSet[str]  # 清单里的文件；不在里面的不发出去


# ---------------------------------------------------------------------- 读一份包


class _Folder:
    """目录里的界面包。"""

    def __init__(self, root: Path):
        self.root = root

    def names(self) -> Iterator[str]:
        for folder, folders, files in os.walk(self.root):
            for name in folders + files:
                path = Path(folder) / name
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode) or name == ".DS_Store":  # 在访达里打开过就会有
                    continue
                if not stat.S_ISREG(mode):
                    raise BundleError(f"不是普通文件：{path.relative_to(self.root).as_posix()}")
                yield path.relative_to(self.root).as_posix()

    def read(self, name: str, limit: int) -> bytes:
        with open(self.root / name, "rb") as handle:
            return _limited(handle.read(limit + 1), name, limit)

    def close(self) -> None:
        pass


class _Zip:
    """zip 里的界面包，``manifest.json`` 在最外层。"""

    def __init__(self, path: Path):
        import zipfile  # 平时用不到，不拖慢启动

        try:
            self.archive = zipfile.ZipFile(path)
        except zipfile.BadZipFile as exc:
            raise BundleError(f"不是目录，也不是 zip：{exc}") from exc

    def names(self) -> Iterator[str]:
        for info in self.archive.infolist():
            if info.is_dir():
                continue
            kind = stat.S_IFMT(info.external_attr >> 16)
            if kind not in (0, stat.S_IFREG):
                raise BundleError(f"不是普通文件：{info.filename}")
            yield info.filename

    def read(self, name: str, limit: int) -> bytes:
        with self.archive.open(name) as handle:
            return _limited(handle.read(limit + 1), name, limit)

    def close(self) -> None:
        self.archive.close()


def _limited(data: bytes, name: str, limit: int) -> bytes:
    if len(data) > limit:
        raise BundleError(f"太大：{name}")
    return data


def _parse(data: bytes, version: str) -> Tuple[int, Dict[str, str]]:
    """清单：``(第几个补丁, {文件: SHA-256})``。"""
    try:
        manifest = json.loads(data)
    except (ValueError, RecursionError) as exc:  # 嵌套极深的是 RecursionError
        raise BundleError(f"清单不是 JSON：{exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BundleError("清单的格式不认识")
    if manifest.get("app") != version:
        raise BundleError(f"是给 {manifest.get('app')!r} 的，这里是 {version}")
    patch, files = manifest.get("patch"), manifest.get("files")
    if type(patch) is not int or patch < 1:
        raise BundleError(f"补丁号不对：{patch!r}")
    if not isinstance(files, dict) or len(files) > MAX_FILES:
        raise BundleError("清单里没有文件，或者太多")
    for name, digest in files.items():
        if not _NAME.fullmatch(name) or not name.startswith((APP_WEB, SDK_WEB)):
            raise BundleError(f"不是界面的文件：{name!r}")
        if PurePosixPath(name).suffix not in SUFFIXES:
            raise BundleError(f"界面里不该有这种文件：{name}")
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise BundleError(f"SHA-256 不对：{name}")
    # Mac 的磁盘不分大小写，两个名字会写进同一个文件
    spelled: Dict[str, str] = {}
    for name in files:
        parts = name.split("/")
        for path in ("/".join(parts[: end + 1]) for end in range(len(parts))):
            if spelled.setdefault(path.lower(), path) != path:
                raise BundleError(f"有只差大小写的名字：{spelled[path.lower()]} 和 {path}")
    missing = [name for name in ESSENTIAL if name not in files]
    if missing:
        raise BundleError(f"缺文件：{', '.join(missing)}")
    return patch, files


def _checked(source: Any, version: str, verify: Verify) -> Tuple[int, Dict[str, str], Dict[str, bytes]]:
    """核对一份包：返回 ``(第几个补丁, 清单里的文件, 全部内容)``。有一点对不上就抛 :class:`BundleError`。

    验签名用的、解析用的、写进盘里的是同一份字节：每个文件只读一次。安装时和每次启动时都走这里。"""
    names = list(source.names())
    if MANIFEST not in names:
        raise BundleError(f"没有 {MANIFEST}")
    manifest = source.read(MANIFEST, MAX_MANIFEST)
    signature = source.read(SIGNATURE, MAX_MANIFEST) if SIGNATURE in names else None
    verify(manifest, signature)
    patch, files = _parse(manifest, version)
    wanted = {*files, MANIFEST}
    present = [name for name in names if name != SIGNATURE]
    if len(names) != len(set(names)) or set(present) != wanted:
        different = sorted(set(present) ^ wanted) or ["有重名的文件"]
        raise BundleError(f"文件和清单对不上：{', '.join(different[:5])}")
    contents, left = {}, MAX_BYTES
    for name, digest in files.items():
        data = source.read(name, left)
        left -= len(data)
        if hashlib.sha256(data).hexdigest() != digest:
            raise BundleError(f"内容和清单对不上：{name}")
        contents[name] = data
    try:
        contents[INDEX].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BundleError(f"首页不是 UTF-8：{exc}") from exc
    contents[MANIFEST] = manifest
    if signature is not None:
        contents[SIGNATURE] = signature
    return patch, files, contents


def check(source: Path, version: str, verify: Verify) -> Tuple[int, Dict[str, str], Dict[str, bytes]]:
    """核对一个目录或 zip，见 :func:`_checked`。读不出来的也是 :class:`BundleError`。"""
    reader = _Folder(source) if source.is_dir() else _Zip(source)
    try:
        return _checked(reader, version, verify)
    except BundleError:
        raise
    except Exception as exc:  # noqa: BLE001 - zip 里坏的地方抛什么的都有：密码、压缩方式、校验
        raise BundleError(f"读不出来：{exc!r}") from exc
    finally:
        reader.close()


# ---------------------------------------------------------------------- 写盘


def _write(path: Path, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _sync_folder(path: Path) -> None:
    """改名也要落盘，断电以后才还在。"""
    if os.name == "nt":  # Windows 上打不开目录
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# ---------------------------------------------------------------------- 状态


@dataclass
class _State:
    """``state.json``。只留用着的和上一份，再往前就是出厂的。"""

    active: List[int]  # 用过的补丁，最后一个是现在用的，空的就是出厂的
    highest: int  # 用过的最大的号：补丁号只增不减，旧清单不会把界面换回去
    dropped: List[int]  # 退回过的，不再用
    window: List[int]  # 在 Mac 窗口里打开过、没问题的（webwatch.py）

    @classmethod
    def parse(cls, raw: Dict[str, Any]) -> "_State":
        return cls(
            active=[int(patch) for patch in raw["active"]],
            highest=int(raw["highest"]),
            dropped=[int(patch) for patch in raw["dropped"]],
            window=[int(patch) for patch in raw["window"]],
        )

    def refuses(self, patch: int) -> Optional[str]:
        """不能装这个号的原因。"""
        if patch in self.dropped:
            return f"补丁 {patch} 退回过，不再用"
        if patch in self.active or patch < self.highest:
            return f"补丁 {patch} 不比用过的 {self.highest} 新"
        return None


class WebFiles:
    """现在用哪一份界面。放在 ``app[WEB_KEY]`` 里，除了注明的都在事件循环上调用。"""

    def __init__(self, root: Path, build: str, verify: Verify, version: str = __version__):
        self.root = root
        self.version = version
        self._verify = verify
        self._own_build = build  # 出厂文件的构建号
        self._state = _State([], 0, [], [])
        self._disk = threading.Lock()  # 写盘在别的线程做，一次一件
        self._changing = asyncio.Lock()
        self._asked_at = 0.0  # 最近一次有人取界面文件
        # 换了以后在事件循环上调用，参数是拿 Mac 窗口怎么办：LEAVE、IF_STUCK、RELOAD
        self.on_switch: List[Callable[[str], None]] = []
        self.current: Optional[Bundle] = None
        try:
            self.current = self._load()
        except Exception:  # noqa: BLE001 - 不管什么原因，出厂的文件总在
            log.exception("webbundle：读界面包出错，用应用自带的界面")
            self._state.active = []

    # ------------------------------------------------------------- 用哪一份

    @property
    def build(self) -> str:
        """页面和服务端核对版本用的构建号：换了界面就跟着变，开着的页面据此知道自己过期了。"""
        return f"{self._own_build}+{self.current.patch}" if self.current else self._own_build

    @property
    def can_restore(self) -> bool:
        """现在用的是界面包：能退回上一份，或者出厂的。别的线程也可以看。"""
        return self.current is not None

    def page(self, name: str) -> Path:
        """``whiteboard/web`` 里的一个页面。"""
        return self.find(APP_WEB, name) or resources.web_dir() / name

    def find(self, place: str, tail: str) -> Optional[Path]:
        """``place`` 下的一个文件在界面包里的位置；用着出厂的界面时返回 None。清单里没有的抛 FileNotFoundError。"""
        self._asked_at = time.monotonic()
        bundle = self.current
        if bundle is None:
            return None
        path = bundle.folder / place / tail
        if f"{place}{tail}" in bundle.files:
            if path.is_file():
                return path
            log.error("webbundle.find：界面包 %s 的文件不见了：%s，用应用自带的界面", bundle.patch, path)
            self._state.active = []  # 不写盘：目录多半被删了，下次启动会重新核对
            self._switch(None, LEAVE)
            return None
        raise FileNotFoundError(f"{place}{tail}")

    def refuses(self, patch: int) -> Optional[str]:
        """不能装第 ``patch`` 个补丁的原因，能装是 None。别的线程也可以问：不用下载下来才知道。"""
        return self._state.refuses(patch)

    # ------------------------------------------------------------- 换

    async def install(self, source: Path) -> int:
        """装上一份界面包（目录或 zip）并换过去，返回补丁号。唯一的安装入口。

        不能用时抛 :class:`BundleError`，写不下时抛 :class:`NotWritten`，用着的那份不动。"""
        async with self._changing:
            try:
                bundle, state = await asyncio.to_thread(self._unpack, Path(source))
            except (BundleError, OSError) as exc:
                log.error("webbundle.install：没有装 %s：%s", source, exc)
                raise exc if isinstance(exc, BundleError) else NotWritten(str(exc)) from exc
            await self._quiet()
            self._state = state
            self._switch(bundle, LEAVE)
            log.info("webbundle.install：换上了界面包 %s（构建号 %s）", bundle.patch, self.build)
            return bundle.patch

    async def restore(self) -> bool:
        """用户要「恢复上一版界面」。没有可退回的时候返回 False。"""
        async with self._changing:
            if self.current is None:
                return False
            await self._quiet()
            await self._drop("用户要恢复上一版", RELOAD)
            return True

    async def give_up(self, patch: int, why: str, window: str) -> None:
        """第 ``patch`` 个补丁打不开，退回上一份。已经不用它了就什么也不做。"""
        async with self._changing:
            if self.current is not None and self.current.patch == patch:
                await self._drop(why, window)

    async def _drop(self, why: str, window: str) -> None:
        state = self._state
        bad = state.active.pop()
        state.dropped.append(bad)
        # 上一份换上来之前再核对一次
        previous = await asyncio.to_thread(self._newest_good, state)
        log.warning("webbundle：不再用界面包 %s（%s），退回%s", bad, why, previous.patch if previous else "应用自带的")
        # 先换再写：磁盘写不了，这次运行也要退回去
        self._switch(previous, window)
        await self._save_state()

    def _switch(self, bundle: Optional[Bundle], window: str) -> None:
        self.current = bundle
        inksync_server.BUILD = self.build
        for callback in self.on_switch:
            callback(window)

    async def _quiet(self) -> None:
        """等正在打开的页面取完文件：换在中间，它拿到的一半是旧的、一半是新的（app.js 的 mixed() 兜底）。"""
        limit = time.monotonic() + QUIET_LIMIT
        while time.monotonic() < limit and time.monotonic() - self._asked_at < QUIET:
            await asyncio.sleep(0.05)

    # ------------------------------------------------------------- 打开过没有

    @property
    def opened_in_window(self) -> bool:
        """现在这份在 Mac 窗口里打开过、没问题；出厂的不用看。"""
        return self.current is None or self.current.patch in self._state.window

    async def opened(self, patch: int) -> None:
        """第 ``patch`` 个补丁在 Mac 窗口里打开了。"""
        # 正在换的时候等一等：盘上可能已经是新的那份，这时写会把它写回旧的
        async with self._changing:
            if self.current is not None and self.current.patch == patch and not self.opened_in_window:
                log.info("webbundle：界面包 %s 在 Mac 窗口里打开了", patch)
                self._state.window.append(patch)
                await self._save_state()

    # ------------------------------------------------------------- 盘上的（不在事件循环上）

    def _load(self) -> Optional[Bundle]:
        path = self.root / STATE
        if not path.exists():
            return None
        raw = json.loads(path.read_text("utf-8"))
        if raw["format"] != FORMAT or raw["app"] != self.version:
            log.info("webbundle：界面包是给 %s 的，这里是 %s，作废", raw["app"], self.version)
            _remove(self.root)
            return None
        self._state = _State.parse(raw)
        return self._newest_good(self._state)

    def _newest_good(self, state: _State) -> Optional[Bundle]:
        """最近用过的里面核对得上的那份；对不上的从 ``state`` 里去掉。"""
        while state.active:
            folder = self.root / str(state.active[-1])
            try:
                patch, files, _ = _checked(_Folder(folder), self.version, self._verify)
                if patch != state.active[-1]:
                    raise BundleError(f"清单里写的是补丁 {patch}")
                return Bundle(patch, folder, frozenset(files))
            except Exception as exc:  # noqa: BLE001 - 不管怎么坏的，都是这份不能用，接着看上一份
                log.error("webbundle：界面包 %s 不能用了：%r", folder, exc)
                state.active.pop()
        return None

    def _unpack(self, source: Path) -> Tuple[Bundle, _State]:
        """核对、写盘，都做完了才改 ``state.json``。中间断了，用着的那份和 ``state.json`` 都没动过。"""
        patch, files, contents = check(source, self.version, self._verify)
        before = self._state
        refused = before.refuses(patch)
        if refused:
            raise BundleError(refused)
        # 只留上一份，再往前的装好以后删掉
        state = _State([*before.active[-1:], patch], patch, list(before.dropped), list(before.window))
        with self._disk:
            self.root.mkdir(parents=True, exist_ok=True)
            folder = self.root / str(patch)
            fresh = Path(tempfile.mkdtemp(dir=self.root, prefix=".tmp-"))
            try:
                for name, data in contents.items():
                    path = fresh / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _write(path, data)
                for inner, _folders, _files in os.walk(fresh):
                    _sync_folder(Path(inner))
                if folder.exists():  # 上次写到一半断掉的，没有人在用
                    shutil.rmtree(folder)
                os.replace(fresh, folder)
                _sync_folder(self.root)
                self._write_state(state)
            except BaseException:
                shutil.rmtree(fresh, ignore_errors=True)
                raise
            self._sweep({str(kept) for kept in state.active})
        return Bundle(patch, folder, frozenset(files)), state

    def _sweep(self, keep: set) -> None:
        for path in self.root.iterdir():
            if path.is_dir() and path.name not in keep:
                _remove(path)

    async def _save_state(self) -> None:
        def save() -> None:
            with self._disk:
                self._write_state(self._state)

        try:
            await asyncio.to_thread(save)
        except OSError as exc:
            log.error("webbundle：用着哪份界面没有记下来，下次打开还是原来那份：%s", exc)

    def _write_state(self, state: _State) -> None:
        data = {
            "format": FORMAT,
            "app": self.version,
            "active": state.active,
            "highest": state.highest,
            "dropped": state.dropped,
            "window": [patch for patch in state.window if patch in state.active],
        }
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".tmp-")
        os.close(fd)
        try:
            _write(Path(tmp), json.dumps(data, indent=2).encode("utf-8"))
            os.replace(tmp, self.root / STATE)
            _sync_folder(self.root)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def _remove(path: Path) -> None:
    """删不掉只是多占一点地方。"""
    try:
        shutil.rmtree(path)
    except OSError as exc:
        log.warning("webbundle：删不掉 %s：%s", path, exc)
