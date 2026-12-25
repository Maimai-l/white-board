"""白板上的图片：字段、校验，和原图到白板坐标的换算。

一张图片和一笔笔迹一样存在 ``strokes`` 里，``tool`` 是 ``image``。图片文件另外放（``picturefiles.py``），
这里只记它的名字。字段的含义见 docs/format.md「图片」，页面那边是 ``web/pictures.js``，两边算法一样。

``p`` 是看得见的那一块的左上角和右下角；``size``、``crop`` 说原图多大、四边各裁掉多少（原图的像素）；``rot`` 是
顺时针转了几个 90 度。拖边裁剪、旋转都只改这几项，原图一直完整，去掉 ``crop`` 和 ``rot`` 就还原了。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from inksync import codec, kinds, models

TOOL = "image"
# 图片文件的名字：内容的 SHA-256 的前 40 个十六进制字符
NAME_RE = re.compile(r"[0-9a-f]{40}")
# 原图每边、一共最多多少像素。和页面 pictures.js 的同名常数一致
MAX_SIDE = 50_000
MAX_PIXELS = 120_000_000
# 看得见的那一块每边至少这么大（白板坐标）：存盘时坐标取整到 1/8，再小就可能变成 0
MIN_SHOWN = 0.5
# 看得见的部分每边至少留这么多原图像素
MIN_KEPT = 1.0
# 外框的长宽比要和看得见的那块原图一样，每边允许差这么多（白板坐标）：坐标取整、小数算出来的零头
SLACK = 0.5


def _size(raw: Any) -> Optional[List[int]]:
    if not isinstance(raw, list) or len(raw) != 2:
        return None
    if not all(isinstance(side, int) and not isinstance(side, bool) and 1 <= side <= MAX_SIDE for side in raw):
        return None
    return list(raw) if raw[0] * raw[1] <= MAX_PIXELS else None


def _crop(raw: Any, size: List[int]) -> Optional[List[float]]:
    if raw is None:
        return [0.0] * 4
    if not isinstance(raw, list) or len(raw) != 4 or not all(models.is_number(side) and side >= 0 for side in raw):
        return None
    left, top, right, bottom = (float(side) for side in raw)
    if size[0] - left - right < MIN_KEPT - 1e-6 or size[1] - top - bottom < MIN_KEPT - 1e-6:
        return None
    return [left, top, right, bottom]


def shown_size(size: List[int], crop: List[float], rot: int) -> Tuple[float, float]:
    """看得见的那一块有几个原图像素宽、高，已经转好了。"""
    width, height = size[0] - crop[0] - crop[2], size[1] - crop[1] - crop[3]
    return (height, width) if rot % 2 else (width, height)


def _sides(p: List[float]) -> Tuple[float, float]:
    """外框的宽和高，按存进文件之后的坐标算：收下的那一刻合格，存了再读出来不合格，整块白板会变成只读。"""
    x0, y0, x1, y1 = (round(p[at] * codec.QUANT) / codec.QUANT for at in (0, 1, 3, 4))
    return x1 - x0, y1 - y0


def _undistorted(sides: Tuple[float, float], shown: Tuple[float, float]) -> bool:
    """外框和看得见的那块原图是不是同一个长宽比：两边各给出一段可能的倍数，要有相同的。"""
    ranges = [((side - SLACK) / pixels, (side + SLACK) / pixels) for side, pixels in zip(sides, shown)]
    return max(low for low, _ in ranges) <= min(high for _, high in ranges)


def clean(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """校验一张图片，不合法的返回 None。"""
    p = models.clean_points(raw.get("p"))
    src, rot = raw.get("src"), raw.get("rot", 0)
    size = _size(raw.get("size"))
    if p is None or len(p) != 6 or size is None or not isinstance(src, str) or not NAME_RE.fullmatch(src):
        return None
    if isinstance(rot, bool) or not isinstance(rot, int) or not 0 <= rot <= 3:
        return None
    if any(abs(value) > models.MAX_COORD for value in p):
        return None
    crop = _crop(raw.get("crop"), size)
    if crop is None or min(_sides(p)) < MIN_SHOWN or not _undistorted(_sides(p), shown_size(size, crop, rot)):
        return None
    out = {
        "id": raw["id"],
        "tool": TOOL,
        "color": models.clean_color(raw),
        "w": 1.0,
        "p": [p[0], p[1], 0.0, p[3], p[4], 0.0],
        "dev": models.clean_device(raw),
        "src": src,
        "size": size,
    }
    if any(crop):
        out["crop"] = crop
    if rot:
        out["rot"] = rot
    return out


def bounds(stroke: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """看得见的那一块（白板坐标）。"""
    x0, y0, _, x1, y1, _ = stroke["p"]
    return x0, y0, x1, y1


def matrix(stroke: Dict[str, Any]) -> Tuple[float, float, float, float, float, float]:
    """原图（像素，左上角是原点，y 朝下）到白板坐标：``(a, b, c, d, e, f)``，x' = a·x + c·y + e，y' = b·x + d·y + f。"""
    x0, y0, x1, y1 = bounds(stroke)
    left, top = (stroke.get("crop") or (0.0, 0.0))[:2]
    rot = stroke.get("rot", 0)
    shown = shown_size(stroke["size"], stroke.get("crop") or [0.0] * 4, rot)
    kx, ky = (x1 - x0) / shown[0], (y1 - y0) / shown[1]
    if rot == 0:
        return kx, 0.0, 0.0, ky, x0 - left * kx, y0 - top * ky
    if rot == 1:
        return 0.0, ky, -kx, 0.0, x1 + top * kx, y0 - left * ky
    if rot == 2:
        return -kx, 0.0, 0.0, -ky, x1 + left * kx, y1 + top * ky
    return 0.0, -ky, kx, 0.0, x0 - top * kx, y1 + left * ky


PICTURE = kinds.Kind(
    "picture", (TOOL,), clean, fields=("src", "size", "crop", "rot"), file_version=4, under=True, needs=("src", "size")
)
