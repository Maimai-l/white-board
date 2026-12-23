"""彩色表情的图片：导出文字框时用（textpdf.py）。

苹果的表情字体（Apple Color Emoji）里是一张张图片，没有轮廓，不能像别的字那样把字体嵌进 PDF。这里让系统把表情画成
图片：肤色、国旗、一家人这些由几个字合成的由系统合成，和屏幕上是同一套。只有 Mac 上有；别的系统返回 None。

大小、宽度都跟字号有关：苹果的表情在小字号时画得比字号大（18 号时宽 1.22 个字），宽度又凑成整数，所以按文字框的
字号来画，再把画布放大，不是画一张大的再缩小。
"""

from __future__ import annotations

import io
import logging
import sys
from functools import lru_cache
from typing import NamedTuple, Optional, Tuple

log = logging.getLogger(__name__)

FONT = "AppleColorEmoji"
# 字体里最大的图片是 160 像素，按它的原大画：再大也不会更清楚。18 号字时相当于每英寸 500 像素以上
PIXELS = 160
# 字号是整数、到了这么大，表情就正好一个字宽，再大也只是等比放大（测试 Mac 上量的是 36、72、160、200）。
# 不是整数的宽度凑成整数：40.5 号时宽 41
STEADY = 36.0


class Picture(NamedTuple):
    """一个表情。长度都是字号的倍数，原点在它的左边、基线上，向上为正。"""

    advance: float  # 占的宽度
    box: Tuple[float, float, float, float]  # 图片的左、下、右、上
    size: Tuple[int, int]  # 图片的像素
    rgb: bytes
    alpha: bytes


def picture(text: str, fs: float) -> Optional[Picture]:
    """``text`` 是一个表情（可以由几个字合成），``fs`` 是字号。不是彩色表情、画不出来时是 None。"""
    return _picture(text, drawn_at(fs))


def drawn_at(fs: float) -> float:
    """照哪个字号画：同一个表情，这个数一样时就是同一张图片。"""
    return STEADY if fs >= STEADY and fs == int(fs) else fs


@lru_cache(maxsize=128)
def _picture(text: str, fs: float) -> Optional[Picture]:
    if sys.platform != "darwin":
        return None
    try:
        return _mac_picture(text, fs)
    except Exception:  # noqa: BLE001 - 一个表情画不出来不能让整份导出失败
        log.exception("emoji.picture：%s 画不出来，导出成空白", " ".join("U+%04X" % ord(ch) for ch in text))
        return None


def _mac_picture(text: str, fs: float) -> Optional[Picture]:
    import AppKit
    import objc
    from PIL import Image

    from .textpdf import _mac_font_for  # noqa: WPS433 - textpdf 用到这个模块

    with objc.autorelease_pool():
        if str(_mac_font_for(text, False, fs).fontName()) != FONT:
            return None
        attributes = {"NSFont": AppKit.NSFont.fontWithName_size_(FONT, fs)}
        one = AppKit.NSAttributedString.alloc().initWithString_attributes_("😀", attributes).size().width
        drawn = AppKit.NSAttributedString.alloc().initWithString_attributes_(text, attributes)
        advance = drawn.size().width
        scale = PIXELS / one
        # 左右各留半个字、上面两个字、下面一个字，画完再裁
        width, height = round((advance + fs) * scale), round(3 * fs * scale)
        bitmap = AppKit.NSBitmapImageRep.alloc()
        bitmap = bitmap.initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(  # noqa: E501
            None, width, height, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0
        ).bitmapImageRepByRetaggingWithColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
        AppKit.NSGraphicsContext.saveGraphicsState()
        try:
            AppKit.NSGraphicsContext.setCurrentContext_(
                AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap)
            )
            zoom = AppKit.NSAffineTransform.transform()
            zoom.scaleBy_(scale)
            zoom.concat()
            drawn.drawWithRect_options_(((fs / 2, fs), (0, 0)), 0)  # 不给选项时原点就是基线
        finally:
            AppKit.NSGraphicsContext.restoreGraphicsState()
        png = bytes(bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}))
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    left, top, right, bottom = image.getchannel("A").getbbox() or (0, 0, 1, 1)
    image = image.crop((left, top, right, bottom))
    unit = scale * fs
    return Picture(
        advance=advance / fs,
        box=(left / unit - 0.5, (height - bottom) / unit - 1, right / unit - 0.5, (height - top) / unit - 1),
        size=image.size,
        rgb=image.convert("RGB").tobytes(),
        alpha=image.getchannel("A").tobytes(),
    )
