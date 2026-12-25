"""读图片的活，在子进程里做（``docworker.OPS`` 里登记，经 ``docproc.call`` 来）。

粘贴进来的文件可能是伪装的、坏的，或者很小一个文件解开几十 GB。应用自己的进程里不解码：崩溃、超时、吃光内存
都只是这一次没做成（规矩见 ``docproc``）。看文件头就知道多大，超过上限的不解码。

这里不能引用 inksync 和 ``pictures``：子进程会跟着加载整个网页服务，每开一个多花半秒，翻 PDF 也变慢。
"""

from __future__ import annotations

import functools
import logging
import math
import struct
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import inkpdf

log = logging.getLogger(__name__)

# 原图每边、一共最多多少像素。和页面 picture-upload.js 的同名常数一致
MAX_SIDE = 50_000
MAX_PIXELS = 120_000_000
# 给屏幕用的：尺码按 4:3 折算，最长的一边到显卡贴图的上限为止。和页面 picture-shrink.js 的一样
VIEW_SHAPE = 3 / 4
MAX_VIEW_SIDE = 16_384
# Pillow 认的格式很多，有的（EPS）要另外起程序：只开这几种。手机拍的带附图的 JPEG 打开后叫 MPO
FORMATS = ("JPEG", "PNG", "GIF", "WEBP", "BMP", "TIFF")
# 解开之后每边最多 8 位的几种样子，别的先换成它们
PLAIN = ("RGB", "RGBA", "L")
ORIENTATION = 0x0112
# 导出 PDF 时不能原样放进去的（不是 JPEG），最多放这么多像素：A4 整页 600 dpi 是 3500 万
MAX_EMBED_PIXELS = 36_000_000
# 不透明的无损图，压出来比这个大就改用 JPEG：iPad 上打开一张要等很久
MAX_LOSSLESS_BYTES = 4_000_000
MAX_PROFILE_BYTES = 1 << 20


def _refusal():
    from .docworker import DocError  # noqa: WPS433 - docworker 引用本模块

    return DocError


def _refuse(text: str):
    return _refusal()(text)


def _never_surprising(work):
    """没料到的异常也说成「这张图不行」：图片千奇百怪，一张坏的只画灰框，不能让整块白板导不出来。

    内存不够照样抛出去：不是图片的错，再试一次可能就好了。
    """

    @functools.wraps(work)
    def guarded(task, path: str, **args):
        try:
            return work(task, path, **args)
        except (MemoryError, _refusal()):
            raise
        except Exception as exc:
            log.error("pictureworker.%s：%s 出了没料到的错：%s", work.__name__, Path(path).name, traceback.format_exc())
            raise _refuse("无法打开这张图片") from exc

    return guarded


def _open(path: str):
    """打开一张图，只读文件头：``(图, 转正之后的大小, 要转的方向 1–8)``。动图停在第一帧。"""
    from PIL import Image, UnidentifiedImageError  # noqa: WPS433

    Image.MAX_IMAGE_PIXELS = None  # 多大能收由下面判断，超过时给用户看的话才说得清楚
    try:
        image = Image.open(path, formats=FORMATS)
    except UnidentifiedImageError as exc:
        raise _refuse("不支持这种图片") from exc
    except Exception as exc:  # noqa: BLE001 - 坏文件什么异常都可能抛：struct.error、SyntaxError……
        log.warning("pictureworker：%s 打不开：%r", Path(path).name, exc)
        raise _refuse("无法打开这张图片") from exc
    width, height = image.size
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
        raise _refuse(f"图片的边长超过 {MAX_SIDE} 像素")
    if width * height > MAX_PIXELS:
        raise _refuse(f"图片超过 {MAX_PIXELS // 10_000} 万像素")
    turn = _orientation(image)
    return image, (height, width) if turn >= 5 else (width, height), turn


def _orientation(image) -> int:
    try:
        turn = image.getexif().get(ORIENTATION, 1)
    except Exception as exc:  # noqa: BLE001 - 拍摄信息坏了不影响图本身，当成没转过
        log.warning("pictureworker：读不出图片的方向，当成正的：%r", exc)
        return 1
    return turn if isinstance(turn, int) and 1 <= turn <= 8 else 1


def _load(image) -> None:
    try:
        image.load()
    except Exception as exc:  # noqa: BLE001 - 同上
        log.warning("pictureworker：图片解不开：%r", exc)
        raise _refuse("无法打开这张图片") from exc


def _see_through(image) -> bool:
    return image.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in image.info


def _plain(image):
    """换成 8 位的 RGB、RGBA 或灰度。"""
    if _see_through(image):
        if image.mode == "La":  # 透明度乘进去了的灰度，macOS 存的 TIFF 是这样。Pillow 不会直接换成 RGBA
            image = image.convert("LA")
        image = image.convert("RGBA")
        return image if image.getextrema()[3][0] < 255 else image.convert("RGB")
    if image.mode in PLAIN:
        return image
    if image.mode.startswith("I"):  # 16 位的灰度：直接 convert 会把亮的都截成白的
        return image.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    return image.convert("RGB")


def _profile(image, plain) -> Optional[bytes]:
    """原图的颜色描述文件：iPhone 的照片是 Display P3，丢了它颜色会变淡。换过颜色模式的不能再用。"""
    data = image.info.get("icc_profile")
    if not isinstance(data, bytes) or len(data) > MAX_PROFILE_BYTES or len(data) < 128:
        return None
    space = {b"RGB ": ("RGB", "RGBA"), b"GRAY": ("L",)}.get(data[16:20], ())
    return data if plain.mode in space and image.mode not in ("CMYK", "YCCK", "LAB") else None


# ------------------------------------------------------------------ 能做的事


@_never_surprising
def picture_check(task, path: str) -> Dict[str, Any]:
    """整张解开、换好颜色：坏的、只到了一半的、画不出来的不收。返回格式和转正之后的大小。"""
    task.at(0)
    image, (width, height), _turn = _open(path)
    with image:
        _load(image)
        _plain(image)
        return {"format": "JPEG" if image.format == "MPO" else image.format, "size": [width, height]}


def view_scale(width: int, height: int, span: int) -> float:
    """给屏幕用的一份缩到几倍，不放大。``span`` 是尺码：一般就是长边；很长的图（长边超过短边的 4/3）按总像素
    折算，和同一档 4:3 的照片一样多。只按长边限制的话，1170×16000 的长截图只剩 300 宽。

    页面 picture-shrink.js 的 spanOf、viewScale 是同一个算法：它按这个尺码挑要哪一档。
    """
    own = min(max(width, height), math.sqrt(width * height / VIEW_SHAPE))
    return min(1.0, span / own, MAX_VIEW_SIDE / max(width, height))


@_never_surprising
def picture_view(task, path: str, out: str, span: int) -> Dict[str, Any]:
    """给屏幕用的一份，尺码最多 ``span``（view_scale），写到 ``out``：已经转正，动图只有第一帧，不会比原图大。"""
    task.at(0)
    image, size, turn = _open(path)
    scale = view_scale(*size, span)
    lossy = image.format in ("JPEG", "MPO")
    if lossy and scale < 1:
        # JPEG 能直接解成一半、四分之一大：几千万像素的照片省下大半时间和内存
        image.draft(None, (max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    _load(image)
    done = _plain(image)
    profile = _profile(image, done)
    target = (max(1, round(size[0] * scale)), max(1, round(size[1] * scale)))
    done = _turned(done, turn)
    if done.size != target:
        done = done.resize(target, resample=3, reducing_gap=3.0)  # 3 是 BICUBIC
    extra = {"icc_profile": profile} if profile else {"icc_profile": None}
    if done.mode == "RGBA" or not lossy:
        done.save(out, "PNG", compress_level=6, **extra)
        if done.mode == "RGBA" or Path(out).stat().st_size <= MAX_LOSSLESS_BYTES:
            return {"type": "image/png", "size": list(target)}
    done.save(out, "JPEG", quality=92, subsampling=0, **extra)
    return {"type": "image/jpeg", "size": list(target)}


def _turned(image, turn: int):
    """按 EXIF 的方向转正。"""
    from PIL.Image import Transpose as T  # noqa: WPS433

    how = {
        2: T.FLIP_LEFT_RIGHT,
        3: T.ROTATE_180,
        4: T.FLIP_TOP_BOTTOM,
        5: T.TRANSPOSE,
        6: T.ROTATE_270,
        7: T.TRANSVERSE,
        8: T.ROTATE_90,
    }.get(turn)
    return image if how is None else image.transpose(how)


@_never_surprising
def picture_embed(task, path: str, folder: str) -> Dict[str, Any]:
    """放进 PDF 的一份：像素数据写成 ``folder`` 里的 ``data``，透明度写成 ``mask``，颜色描述文件写成 ``icc``。

    JPEG 原样放，不重新压缩，方向由画的时候转（``turn``）；别的压成 PNG 那样逐行预测的无损数据。
    """
    task.at(0)
    image, size, turn = _open(path)
    where = Path(folder)
    if image.format in ("JPEG", "MPO") and image.mode in ("RGB", "L"):
        profile = _profile(image, image)
        width, height = image.size
        colors = 3 if image.mode == "RGB" else 1
        (where / "data").write_bytes(Path(path).read_bytes())
        out: Dict[str, Any] = {"filter": "DCT", "size": [width, height], "colors": colors, "turn": turn}
    else:
        _load(image)
        done = _plain(image)
        profile = _profile(image, done)
        done = _turned(done, turn)
        pixels = done.width * done.height
        if pixels > MAX_EMBED_PIXELS:
            k = (MAX_EMBED_PIXELS / pixels) ** 0.5
            log.info("pictureworker：%s 有 %d 万像素，放进 PDF 时缩小", Path(path).name, pixels // 10_000)
            done = done.resize((max(1, int(done.width * k)), max(1, int(done.height * k))), resample=3)
        if done.mode == "RGBA":
            (where / "mask").write_bytes(_predicted(done.getchannel("A")))
            done = done.convert("RGB")
        (where / "data").write_bytes(_predicted(done))
        colors = 3 if done.mode == "RGB" else 1
        out = {"filter": "PNG", "size": [done.width, done.height], "colors": colors, "turn": 1}
    if profile:
        (where / "icc").write_bytes(inkpdf.flate(profile))
    return out


def _predicted(image) -> bytes:
    """一张 8 位的图存成 PNG，取出里面压好的数据：PDF 认同样的写法（/Predictor 15），比直接压缩小得多。"""
    import io  # noqa: WPS433

    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=6, icc_profile=None)
    data, at, parts = buffer.getvalue(), 8, []  # type: Tuple[bytes, int, List[bytes]]
    while at + 8 <= len(data):
        length, name = struct.unpack(">I4s", data[at : at + 8])
        if name == b"IDAT":
            parts.append(data[at + 8 : at + 8 + length])
        at += 12 + length
    return b"".join(parts)


OPS = (picture_check, picture_view, picture_embed)
