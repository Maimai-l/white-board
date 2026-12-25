"""内容种类登记表（白板应用）：每种内容怎么校验、存盘（inksync 的 ``kinds.Kind``），怎么导出。

加一种新内容：校验和导出写在它自己的文件里，在下面加一行 ``register``；页面那边在 ``kinds.js`` 加一行。
收操作、存盘、导出 PDF 和 PNG 都查表，别处不用改。各种内容共同的规矩见 docs/format.md「内容种类」。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from inksync import kinds, models

from . import inkpdf, picturepdf, pictures, textpdf

log = logging.getLogger(__name__)

Box = Tuple[float, float, float, float]


class Export(NamedTuple):
    """``draw(一串同一种的, origin=, matrix=, quant=, dark=)`` 编成 PDF 内容流，参数见 ``inkpdf.content_stream``；
    PNG 是把同一段内容流画成图。"""

    draw: Callable[..., inkpdf.Ink]
    # 一样最多画到哪里（白板坐标），宁可大一点：PNG 只画这么大一块，也用来找它盖住的批注
    bounds: Callable[[Dict[str, Any]], Box]
    # 算得更准的 bounds，PNG 分组时看两样挨不挨着；不写就用 bounds
    tight: Optional[Callable[[Dict[str, Any]], Box]] = None


_exports: Dict[str, Export] = {}


def register(kind: kinds.Kind, export: Export) -> None:
    kinds.register(kind)
    _exports[kind.name] = export


def export_of(stroke: Dict[str, Any]) -> Export:
    return _exports[kinds.of(stroke).name]


def _draw_ink(strokes, origin, matrix, quant, dark) -> inkpdf.Ink:
    return inkpdf.Ink(*inkpdf.content_stream(strokes, origin=origin, matrix=matrix, quant=quant, dark=dark), [])


def _draw_text(strokes, origin, matrix, quant, dark) -> inkpdf.Ink:
    done = textpdf.text_content(strokes, origin=origin, matrix=matrix)
    return inkpdf.Ink(done.content, set(), done.fonts)


def _text_bounds(stroke: Dict[str, Any]) -> Box:
    x0, y0, x1, y1 = textpdf.bbox(stroke)
    size = textpdf.font_size(stroke)  # 斜体、仿粗体和外伸的字形可能出框一点
    return x0 - size, y0 - size, x1 + size, y1 + size


def _unknown_bounds(stroke: Dict[str, Any]) -> Box:
    return inkpdf.ink_bounds({**stroke, "w": 0.0})  # 只看 p，和屏幕上一样


def _skip_unknown(strokes, origin, matrix, quant, dark) -> inkpdf.Ink:
    """以后的版本才有的内容：不知道怎么画，跳过，别的照样导出。"""
    tools = ", ".join(sorted({stroke["tool"] for stroke in strokes}))
    log.warning("contentkinds：导出时跳过 %d 样这一版不认识的内容（%s）", len(strokes), tools)
    return inkpdf.Ink(b"", set(), [])


def layered(strokes: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按画的次序排：垫在下面的（图片）先画，别的后画，各自照原来的先后。和页面 kinds.js 的 paintOrder 一样。"""
    return sorted(strokes, key=lambda stroke: not kinds.of(stroke).under)


def without_unknown(strokes: Sequence[Dict[str, Any]]) -> Sequence[Dict[str, Any]]:
    """画成图时先去掉不认识的：留着的话，墨迹照它的外框分块，边缘的取整跟着变。"""
    unknown = [stroke for stroke in strokes if models.is_unknown(stroke)]
    if not unknown:
        return strokes
    _skip_unknown(unknown, None, None, None, None)
    return [stroke for stroke in strokes if not models.is_unknown(stroke)]


register(models.INK, Export(_draw_ink, inkpdf.ink_bounds, inkpdf.ink_box))
register(models.TEXT, Export(_draw_text, _text_bounds))
register(pictures.PICTURE, Export(picturepdf.draw, pictures.bounds))
register(models.UNKNOWN, Export(_skip_unknown, _unknown_bounds))
