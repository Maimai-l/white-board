"""图片文件：``docs/picture-<名字>.<扩展名>``，名字是内容的摘要，同样的图只存一份，存好就不再改。

和文档板的原件放在一起，是因为它们要的一样：程序不改写，备份、恢复、换存储目录时跟着走。旧版本（1.3.3）
换版本时也备份 ``docs/``，退回去再升上来，图片还在。

这里不解码图片，要看内容的都交给子进程（``pictureworker.py``）。什么时候清掉没人用的在 ``picturekeep.py``。
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import json
import logging
import math
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, BinaryIO, Dict, Iterable, List, Optional, Set, Tuple

from inksync.storage import atomic_write

from . import docproc, originals, pictures
from .docworker import DocError

log = logging.getLogger(__name__)

PREFIX = "picture-"
MAX_BYTES = 64 * 1024 * 1024
# 收下一张以后磁盘至少还要剩这么多：留给白板存盘
MIN_FREE = 200 * 1024 * 1024
# 给屏幕用的尺码（pictureworker.py 的 view_scale，一般就是长边）最多这么多；和页面 picture-files.js 的 LEVELS
# 最大一档一样
MAX_VIEW = 4096
MIN_VIEW = 64
VIEW_CACHE_BYTES = 64 * 1024 * 1024
# 白板文件里跟着走的图片放在这一项里：{名字: base64}
CARRIED = "pictures"
CHUNK = 3 * 256 * 1024  # 一次读这么多编成 base64，是 3 的倍数才接得上
SUFFIXES = {"JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "WEBP": ".webp", "BMP": ".bmp", "TIFF": ".tif"}
TYPES = {".jpg": "image/jpeg", ".png": "image/png"}
# HEIC 用系统自带的命令换成 JPEG：Pillow 不认它，解码库要另外授权，也会让应用大几 MB
SIPS = Path("/usr/bin/sips")
SIPS_SECONDS = 60
FRESH_SECONDS = 7 * 86400.0
# 分成两条、开头是固定的字：正则可以直接跳过去找。几十 MB 的白板只要几十毫秒，不然要几秒，这期间别的线程都停着
_NAMES = re.compile(rb'"([0-9a-f]{40})'), re.compile(rb"picture-([0-9a-f]{40})")


class Incomplete(DocError):
    """只到了一半，或者路上坏了：再传一次就好，和用不了的图片不是一回事。"""


def name_of(body: bytes) -> str:
    """图片文件的名字，页面 picture-files.js 也这样算。"""
    return hashlib.sha256(body).hexdigest()[:40]


def names_in(raw: bytes) -> Set[str]:
    """白板文件（解压后的 JSON 原文）里提到的图片。照字面找，不管在哪个字段里：以后的版本换了写法，
    这一版也不会把它还用着的清掉。多认了只是晚一点清。"""
    return {found.decode("ascii") for pattern in _NAMES for found in pattern.findall(raw)}


def kind_of(body: bytes) -> str:
    """看开头几个字节是什么格式：``SUFFIXES`` 里的一种、``HEIC``，或者空串。不信文件名。"""
    if body.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if body[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "WEBP"
    if body[:4] in (b"II*\0", b"MM\0*"):
        return "TIFF"
    if body[:2] == b"BM":
        return "BMP"
    if body[4:8] == b"ftyp" and body[8:12] in (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"):
        return "HEIC"
    return ""


class PictureFiles:
    def __init__(self, folder: Path) -> None:
        self.folder = folder  # docs/
        self._sizes: Dict[str, List[int]] = {}
        self._views: "OrderedDict[Tuple[str, int], Tuple[bytes, str]]" = OrderedDict()
        self._guard = threading.Lock()  # 存、清、画好的图几个线程都用
        self._wanted: Dict[str, float] = {}  # 刚收下的：放它的操作还在路上，不能清

    # ------------------------------------------------------------ 查

    def path(self, src: str) -> Optional[Path]:
        if not isinstance(src, str) or not pictures.NAME_RE.fullmatch(src):
            return None
        return next((path for path in map(self._at(src).with_suffix, SUFFIXES.values()) if path.is_file()), None)

    def _at(self, src: str) -> Path:
        return self.folder / f"{PREFIX}{src}"

    def names(self) -> Dict[str, Path]:
        """现在存着的全部图片：名字 → 文件。"""
        found = {path.stem[len(PREFIX) :]: path for path in self.folder.glob(f"{PREFIX}*")}
        return {name: path for name, path in found.items() if pictures.NAME_RE.fullmatch(name)}

    def missing(self, strokes: Iterable[Any]) -> int:
        """这些笔画用到的图片里，有几张没有文件。"""
        return sum(self.path(src) is None for src in _used_by({"strokes": list(strokes)}))

    # ------------------------------------------------------------ 存

    def make_room(self, size: int) -> None:
        """再存 ``size`` 字节放得下吗，放不下抛 ``OSError``。"""
        if shutil.disk_usage(self.folder.parent).free - size < MIN_FREE:
            raise OSError(errno.ENOSPC, "磁盘剩余空间太少")

    def hold(self, src: str) -> bool:
        """这张图有没有。有的话从现在起当成刚收下的：要用它的白板正在进来，正在进行的清理不能删它。"""
        with self._guard:
            if self.path(src) is None:
                return False
            self._wanted[src] = time.monotonic()
            return True

    def add(self, body: bytes, expected: str = "") -> Dict[str, Any]:
        """收下一张图片（工作线程），返回 ``{src, width, height}``。看过内容才存；不能用的抛 :class:`DocError`。

        ``expected`` 是页面算的名字：对不上就是只到了一半，或者路上坏了。
        """
        if not body:
            raise DocError("图片文件为空")
        if expected and expected != name_of(body):
            raise Incomplete("图片没有传完整")
        kind = kind_of(body)
        if kind == "HEIC":
            body = _from_heic(body)
            kind = kind_of(body)
        if kind not in SUFFIXES:
            raise DocError("不支持这种图片")
        src = name_of(body)
        path = self.path(src)
        size = self._sizes.get(src) if path is not None else None
        if size is None:
            # 先在别处看过再放进来：docs/ 里的都是能用的
            with tempfile.TemporaryDirectory(prefix="whiteboard-picture-") as folder:
                incoming = Path(folder) / f"{src}{SUFFIXES[kind]}"
                incoming.write_bytes(body)
                size = docproc.call("picture_check", incoming, remember=False).value["size"]
        self._put(src, kind, body)
        self._sizes[src] = size
        return {"src": src, "width": size[0], "height": size[1]}

    def _put(self, src: str, kind: str, body: bytes) -> None:
        with self._guard:
            self._wanted[src] = time.monotonic()
            path = self.path(src)
            if path is None or not _holds(path, body):
                if path is not None:
                    log.warning("picturefiles._put：%s 在磁盘上坏了，用刚收到的重写", path.name)
                atomic_write(path or self._at(src).with_suffix(SUFFIXES[kind]), body)

    def discard(self, src: str) -> bool:
        """删掉一张没有白板用着的（``picturekeep``）。这个进程里刚收下过的不删，返回 False。"""
        with self._guard:
            path = self.path(src)
            if path is None or time.monotonic() - self._wanted.get(src, -math.inf) < FRESH_SECONDS:
                return False
            path.unlink()
            self._sizes.pop(src, None)
            return True

    def take(self, src: str, body: bytes) -> bool:
        """收下跟着白板文件来的一张：名字和内容对得上、开头像图片就存，不解码（画的时候在子进程里解）。
        存不下抛 ``OSError``。"""
        kind = kind_of(body)
        if name_of(body) != src or kind not in SUFFIXES or len(body) > MAX_BYTES:
            log.warning("picturefiles.take：跟着白板来的图片 %s 不完整或者不是图片，不收", src)
            return False
        self._put(src, kind, body)
        return True

    # ------------------------------------------------------------ 看

    def view(self, src: str, span: int) -> Tuple[bytes, str]:
        """给屏幕用的一份 ``(内容, 类型)``（工作线程）。没有这张图抛 ``FileNotFoundError``。"""
        span = max(MIN_VIEW, min(MAX_VIEW, span))
        path = self.path(src)
        if path is None:
            raise FileNotFoundError(src)
        with self._guard:
            found = self._views.get((src, span))
            if found is not None:
                self._views.move_to_end((src, span))
                return found
        with tempfile.TemporaryDirectory(prefix="whiteboard-picture-") as folder:
            out = Path(folder) / "view"
            done = docproc.call("picture_view", path, out=str(out), span=span).value
            made = out.read_bytes(), done["type"]
        with self._guard:
            self._views[(src, span)] = made
            while len(self._views) > 1 and sum(len(body) for body, _ in self._views.values()) > VIEW_CACHE_BYTES:
                self._views.popitem(last=False)
        return made

    # ------------------------------------------------------------ 跟着白板文件走

    def pack(self, data: bytes, out: BinaryIO) -> None:
        """白板文件放进它用到的图片，写到 ``out``：发给别人、换一台电脑时，一个文件就够。读不出来的原样写。

        图片一段一段地读和写，几百 MB 也不整个放进内存。它们本来就压过，只把 base64 多出来的三分之一压回去。
        """
        try:
            raw = zlib.decompress(data)
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, zlib.error) as exc:
            log.warning("picturefiles.pack：白板文件读不出来，不带图片：%s", exc)
            out.write(data)
            return
        carried = []
        for src in sorted(_used_by(payload)):
            path = self.path(src)
            if path is None:
                log.warning("picturefiles.pack：图片 %s 的文件不在，导出的白板文件里没有它", src)
                continue
            carried.append((src, path))
        if not carried:
            out.write(data)
            return
        payload.pop(CARRIED, None)
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        packed = _Zlib(out)
        packed.write(text[:-1] + b',"%s":{' % CARRIED.encode("ascii"))
        packed.barely()
        for at, (src, path) in enumerate(carried):
            packed.write(b'%s"%s":"' % (b"," if at else b"", src.encode("ascii")))
            with path.open("rb") as file:
                while chunk := file.read(CHUNK):
                    packed.write(base64.b64encode(chunk))
            packed.write(b'"')
        packed.write(b"}}")
        packed.close()

    def unpack(self, payload: Dict[str, Any]) -> None:
        """白板文件里带着图片的，取出来存好，并从 ``payload`` 里去掉。

        打开、导入都先过这里。1.3.3 导入时原样留在 ``boards/`` 的文件里，不先取出来，下一次存盘就没了。
        存不下抛 ``OSError``，这块白板就不能改，文件原样留着。
        """
        carried = payload.get(CARRIED)
        if not isinstance(carried, dict):
            return
        for src, text in carried.items():
            self.hold(src)
            try:
                body = base64.b64decode(text, validate=True)
            except (TypeError, ValueError, binascii.Error) as exc:
                log.warning("picturefiles.unpack：白板文件里的图片 %s 读不出来：%s", str(src)[:40], exc)
                continue
            self.take(src, body)
        del payload[CARRIED]

    def bring(self, path: Path) -> None:
        """导入 ``path`` 这块白板之前，把它所在的存储目录或者备份里的图片带过来；已经有的留住，不让清理删掉。

        要在导入之前做：先有白板、后留住图片的话，中间正好清理就没了。
        """
        try:
            payload = json.loads(zlib.decompress(path.read_bytes()).decode("utf-8"))
        except (OSError, ValueError, zlib.error) as exc:
            log.warning("picturefiles.bring：%s 读不出来：%s", path.name, exc)
            return
        carried = payload.get(CARRIED)
        needed = {src for src in _used_by(payload) if not self.hold(src)}
        needed -= carried.keys() if isinstance(carried, dict) else set()
        nearby = originals.beside(path) if needed else {}
        for src in needed:
            names = (f"{PREFIX}{src}{suffix}" for suffix in SUFFIXES.values())
            found = next((nearby[name] for name in names if name in nearby), None)
            if found is None:
                log.warning("picturefiles.bring：导入的 %s 用到的图片 %s 找不到，显示成灰框", path.name, src)
                continue
            try:
                body = found.read_bytes()
            except OSError as exc:
                log.warning("picturefiles.bring：%s 读不出来，显示成灰框：%s", found, exc)
                continue
            self.take(src, body)


def _holds(path: Path, body: bytes) -> bool:
    """文件里是不是正好这些内容。读不出来算不是。"""
    try:
        return path.stat().st_size == len(body) and path.read_bytes() == body
    except OSError as exc:
        log.warning("picturefiles._holds：%s 读不出来：%s", path, exc)
        return False


class _Zlib:
    """往 ``out`` 写一份和 ``zlib.compress`` 一样格式的数据，中途可以换压缩的办法。"""

    def __init__(self, out: BinaryIO) -> None:
        self.out = out
        self.sum = zlib.adler32(b"")
        self.how = zlib.compressobj(6, zlib.DEFLATED, -zlib.MAX_WBITS)
        out.write(b"\x78\x9c")

    def barely(self) -> None:
        """后面的只按字符出现的多少压，不找重复的：快几倍，压不动的数据上也省不了更多。"""
        self.out.write(self.how.flush(zlib.Z_SYNC_FLUSH))
        self.how = zlib.compressobj(1, zlib.DEFLATED, -zlib.MAX_WBITS, 8, zlib.Z_HUFFMAN_ONLY)

    def write(self, data: bytes) -> None:
        self.sum = zlib.adler32(data, self.sum)
        self.out.write(self.how.compress(data))

    def close(self) -> None:
        self.out.write(self.how.flush() + self.sum.to_bytes(4, "big"))


def _used_by(payload: Any) -> Set[str]:
    strokes = payload.get("strokes") if isinstance(payload, dict) else None
    found = {s.get("src") for s in strokes or () if isinstance(s, dict) and s.get("tool") == pictures.TOOL}
    return {src for src in found if isinstance(src, str) and pictures.NAME_RE.fullmatch(src)}


def _from_heic(body: bytes) -> bytes:
    """iPhone 的 HEIC 换成 JPEG。macOS 自带的 ``sips`` 在自己的进程里解，坏文件影响不到应用。

    没有 sips 的（Linux、Windows）不收，说清楚怎么办。大小先问过再解：和别的图片同一个上限。
    """
    if not SIPS.exists():
        raise DocError("请先将 HEIC 图片转换为 JPEG")
    with tempfile.TemporaryDirectory(prefix="whiteboard-heic-") as folder:
        source, out = Path(folder) / "in.heic", Path(folder) / "out.jpg"
        source.write_bytes(body)
        told = _sips("-g", "pixelWidth", "-g", "pixelHeight", str(source))
        sides = [int(value) for value in re.findall(rb"pixel(?:Width|Height): (\d+)", told)]
        if len(sides) != 2:
            raise DocError("无法打开这张图片")
        if max(sides) > pictures.MAX_SIDE or sides[0] * sides[1] > pictures.MAX_PIXELS:
            raise DocError(f"图片超过 {pictures.MAX_PIXELS // 10_000} 万像素")
        _sips("-s", "format", "jpeg", "-s", "formatOptions", "95", str(source), "--out", str(out))
        try:
            return out.read_bytes()
        except OSError as exc:
            log.warning("picturefiles._from_heic：sips 没有写出文件：%s", exc)
            raise DocError("无法打开这张图片") from exc


def _sips(*args: str) -> bytes:
    try:
        done = subprocess.run([str(SIPS), *args], capture_output=True, timeout=SIPS_SECONDS, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("picturefiles._sips：换不成 JPEG：%s %s", exc, (getattr(exc, "stderr", b"") or b"")[-300:])
        raise DocError("无法打开这张图片") from exc
    return done.stdout
