"""导出 PDF 时，让写在原件批注、表单域上面的笔迹仍然在上面。

阅读器总是把批注（文字批注、图章、高亮、表单域……）画在页面内容上面，笔迹写在页面内容里就被盖住了；
屏幕上笔迹在最上面。把笔迹也写成批注不行：表单域又画在别的批注上面。所以把笔迹碰到的那几个批注的外观
画进页面内容（一个 Form XObject），笔迹接在后面，原来的批注留在文件里，但不再画出来。

没碰到的批注、链接和表单域一点不动。便笺和附件的图标也不动：画成死的以后就点不开了。
"""

from __future__ import annotations

import io
import logging
import math
from collections import Counter
from typing import Any, Callable, Dict, List, Sequence, Tuple

from . import inkpdf

log = logging.getLogger(__name__)

# 会盖住页面内容的批注。不在里面的（便笺、附件、链接、弹出窗口、声音、影片……）要能点开，不处理
_BAKED = {
    "/FreeText",
    "/Square",
    "/Circle",
    "/Line",
    "/Polygon",
    "/PolyLine",
    "/Highlight",
    "/Underline",
    "/StrikeOut",
    "/Squiggly",
    "/Stamp",
    "/Ink",
    "/Caret",
    "/Watermark",
    "/Widget",
}
_HIDDEN, _NO_ROTATE, _NO_VIEW = 2, 16, 32
# 看笔迹碰没碰到时，1 pt 画几个像素；页面很大时少画一点，不超过这么多像素
_SCALE = 2.0
_MAX_PIXELS = 4_000_000
# 笔迹边缘发虚的像素，淡到这个程度就不算碰到（满是 255；最淡的荧光笔也有几十）
_FAINT = 8


class _Annot:
    """一个能画进页面的批注：外观、摆在哪里。"""

    def __init__(self, index: int, item, matrix: Sequence[float], drawn=None):
        # ``drawn`` 是 pdfium 现画了外观的同一个批注（:func:`drawn_by_pdfium`），没有就用文件里的
        self.index = index  # 在 /Annots 里第几个
        self.item = item
        self.widget = _kind(item) == "/Widget"
        left, bottom, right, top = _rect(item["/Rect"])
        self.form = _appearance(item if drawn is None else drawn)
        box = _rect(self.form["/BBox"])
        own = [float(v.get_object()) for v in _get(self.form, "/Matrix") or ()] or [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
        corners = [_apply(own, x, y) for x in (box[0], box[2]) for y in (box[1], box[3])]
        x0, x1 = min(p[0] for p in corners), max(p[0] for p in corners)
        y0, y1 = min(p[1] for p in corners), max(p[1] for p in corners)
        # 规范 12.5.5：外观的框经过它自己的矩阵以后，拉到正好盖满 /Rect
        a, d = (right - left) / (x1 - x0), (top - bottom) / (y1 - y0)
        self.place = (a, 0.0, 0.0, d, left - x0 * a, bottom - y0 * d)
        # /Rect 在页面显示坐标里（左上原点）是哪一块
        inverse = _inverse(matrix)
        shown = [_apply(inverse, x, y) for x in (left, right) for y in (bottom, top)]
        self.shown = tuple(f(p[i] for p in shown) for f in (min, max) for i in (0, 1))
        if not all(map(math.isfinite, (*self.place, *self.shown))):
            raise ValueError("坐标不是有限的数")


def bake(
    writer, page, strokes, origin, geometry, uses: Counter, page_resources, needs_drawing: bool, drawn: Callable
) -> Tuple[bytes, Dict[str, Any]]:
    """把 ``strokes`` 碰到的批注画进页面。返回 ``(接在原内容后面、笔迹前面的内容流, 用到的外观)``。

    ``geometry`` 是 ``inkpdf.page_geometry`` 的结果，``uses`` 是每个批注对象在几页里出现（:func:`count`）。
    ``needs_drawing`` 是文件里表单域的外观都不算数（:func:`needs_appearances`），``drawn()`` 是 pdfium 按填的值现画的
    这一页的批注（:func:`drawn_by_pdfium`）。批注写坏了就让它留在原样，只记日志，不影响导出。
    """
    from pypdf.generic import ArrayObject, NameObject  # noqa: WPS433

    items = _items(page)
    found = []
    for index, item in enumerate(items):
        try:
            if not _covers(item, page):
                continue
            fresh = None
            if _kind(item) == "/Widget" and (needs_drawing or _get(item, "/AP") is None):
                fresh = drawn()[index]
                if _kind(fresh) != "/Widget":
                    raise ValueError("和 pdfium 写出来的对不上")
            found.append(_Annot(index, item, geometry[0], fresh))
        except Exception as exc:  # noqa: BLE001 - 写坏的批注什么样都有
            log.info("annots.bake：第 %d 个批注（%s）没法画进页面，留在原样：%r", index + 1, _kind(item), exc)
    touched = _touched(found, strokes, origin, geometry[1], geometry[2])
    if not touched:
        return b"", {}

    replied = {id(_get(item, "/IRT")) for item in items} - {id(None)}
    refs = ArrayObject(page["/Annots"])
    parts: List[bytes] = []
    forms: Dict[str, Any] = {}
    # 表单域画在别的批注上面，画进页面也照这个先后
    for annot in sorted(touched, key=lambda a: a.widget):
        form = annot.form
        if form.indirect_reference.pdf is not writer:
            form = form.clone(writer)
        form[NameObject("/Subtype")] = NameObject("/Form")  # 有的文件漏写，当批注外观时没关系，用 Do 画就不认了
        if _get(form, "/Resources") is None:
            form[NameObject("/Resources")] = page_resources
        ref = form.indirect_reference
        name = f"/WBan{ref.idnum}"
        forms[name] = ref
        numbers = " ".join(f"{value:.5f}".rstrip("0").rstrip(".") for value in annot.place)
        parts.append(f"q {numbers} cm {name} Do Q\n".encode())

        item = annot.item
        if uses[id(item)] > 1:  # 几页共用的批注：这一页的另起一份，别的页不能跟着没了
            item = type(item)(item)
            refs[annot.index] = writer._add_object(item)
        elif getattr(item, "indirect_reference", None) is None:
            refs[annot.index] = writer._add_object(item)
        _silence(writer, item, keep_visible=_has_note(item) or id(annot.item) in replied)
    page[NameObject("/Annots")] = refs
    log.info("annots.bake：笔迹碰到了 %d 个批注，画进页面", len(touched))
    return b"".join(parts), forms


def needs_appearances(root) -> bool:
    """文件说了表单域的外观不算数，要阅读器按填的值现画。程序填的表单常常这样，外观是空的或者是旧的。"""
    flag = _get(_get(root, "/AcroForm"), "/NeedAppearances")
    return bool(getattr(flag, "value", flag))


def drawn_by_pdfium(pdf, indexes: Sequence[int]) -> Dict[int, List[Any]]:
    """原件这几页（从 0 起）的批注，表单域的外观是 pdfium 按填的值画的，也就是屏幕上看到的。

    ``pdf`` 是建好表单环境的 pypdfium2 文档：打开页面时它把该重画的外观画好，存一份出来就读得到。
    画不出来返回空的，记日志。
    """
    import pypdf  # noqa: WPS433
    import pypdfium2.raw as raw  # noqa: WPS433

    try:
        pages = [pdf[index] for index in indexes]
        try:
            buffer = io.BytesIO()
            pdf.save(buffer, flags=raw.FPDF_REMOVE_SECURITY)
        finally:
            for page in pages:
                page.close()
        reader = pypdf.PdfReader(buffer)
        return {index: _items(reader.pages[index]) for index in indexes}
    except Exception as exc:  # noqa: BLE001 - 两个库的异常类型都不稳定
        log.warning("annots.drawn_by_pdfium：表单域的外观画不出来，笔迹下面的留在原样：%r", exc)
        return {}


def count(pages) -> Counter:
    """每个批注对象在几页里出现。"""
    return Counter(id(item) for page in pages for item in _items(page))


def _get(obj, key: str) -> Any:
    """字典里的一项，指向别处的跟过去；没有、写成 null、``obj`` 不是字典的都是 None。

    pypdf 的 ``dict.get`` 不跟着引用走，也不把 null 当成没有。
    """
    from pypdf.generic import NullObject  # noqa: WPS433

    if not isinstance(obj, dict) or key not in obj:
        return None
    value = obj[key]
    return None if isinstance(value, NullObject) else value


def _items(page) -> List[Any]:
    annots = _get(page, "/Annots")
    return [item.get_object() for item in annots] if isinstance(annots, list) else []


def _kind(item) -> Any:
    return _get(item, "/Subtype") if isinstance(item, dict) else type(item).__name__


def _covers(item, page) -> bool:
    """这个批注是不是画在屏幕上、又能画进页面。"""
    if _kind(item) not in _BAKED:
        return False
    flags = int(_get(item, "/F") or 0)
    if flags & (_HIDDEN | _NO_VIEW):
        return False
    if flags & _NO_ROTATE and inkpdf.page_rotation(page):
        return False  # 不跟着页面转的，画进页面就跟着转了
    if _get(item, "/OC") is not None:
        return False  # 跟着图层显示、隐藏的
    return _get(item, "/AP") is not None or _kind(item) == "/Widget"


def _appearance(item):
    """平时显示的那个外观（内容流）。有几种状态的（勾选框）取当前那种，规则和 pdfium 一样。"""
    from pypdf.generic import StreamObject  # noqa: WPS433

    normal = item["/AP"]["/N"].get_object()
    if not isinstance(normal, StreamObject):
        state = _get(item, "/AS")
        if state is None:
            state = _get(item, "/V") or _get(_get(item, "/Parent"), "/V")
            state = state if state in normal else "/Off"
        normal = normal[state].get_object()
    if not isinstance(normal, StreamObject):
        raise ValueError("外观不是内容流")
    return normal


def _rect(value) -> Tuple[float, float, float, float]:
    """理顺的 (左, 下, 右, 上)；没有面积的抛 ``ValueError``。"""
    x0, y0, x1, y1 = (float(v.get_object()) for v in value)
    rect = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    if not (rect[2] - rect[0] > 1e-6 and rect[3] - rect[1] > 1e-6):
        raise ValueError(f"框没有面积：{rect}")
    return rect


def _apply(m: Sequence[float], x: float, y: float) -> Tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _inverse(m: Sequence[float]) -> List[float]:
    a, b, c, d, e, f = m
    det = a * d - b * c
    return [d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det]


def _touched(annots: Sequence[_Annot], strokes, origin, width: float, height: float) -> List[_Annot]:
    """笔迹真的画到了的批注。把笔迹画成一张图来看，所以线宽、压感、擦掉的部分、文字都算得准。"""
    from . import inkraster  # noqa: WPS433 - 没有批注的页用不到

    if not annots:
        return []
    bounds = inkraster._ink_bounds(strokes, origin, 1.0)
    near = [a for a in annots if _overlap(a.shown, bounds)]
    if not near:
        return []
    # 只画有批注的那一块
    left = max(0.0, min(a.shown[0] for a in near))
    top = max(0.0, min(a.shown[1] for a in near))
    right = min(width, max(a.shown[2] for a in near))
    bottom = min(height, max(a.shown[3] for a in near))
    if right <= left or bottom <= top:
        return []
    scale = min(_SCALE, math.sqrt(_MAX_PIXELS / ((right - left) * (bottom - top))))
    x0, y0 = math.floor(left * scale), math.floor(top * scale)
    size = (max(1, math.ceil(right * scale) - x0), max(1, math.ceil(bottom * scale) - y0))
    image = inkraster._render_ink(strokes, x0, y0, *size, origin, scale)
    if image is None:
        return []
    alpha = image.getchannel("A").point(lambda value: 255 if value > _FAINT else 0)
    out = []
    for annot in near:
        a, b, c, d = annot.shown
        box = (
            max(0, math.floor(a * scale) - x0),
            max(0, math.floor(b * scale) - y0),
            min(size[0], math.ceil(c * scale) - x0),
            min(size[1], math.ceil(d * scale) - y0),
        )
        if box[2] > box[0] and box[3] > box[1] and alpha.crop(box).getbbox() is not None:
            out.append(annot)
    return out


def _overlap(a: Sequence[float], b: Sequence[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _has_note(item) -> bool:
    """有人在这个批注上附了话（高亮、图形上的说明），隐藏了就看不到了。文字批注的话就是画出来的字，不算。"""
    if _kind(item) in ("/Widget", "/FreeText", "/Watermark"):
        return False
    return bool(str(_get(item, "/Contents") or "").strip())


def _silence(writer, item, keep_visible: bool) -> None:
    """批注留着，但不再画出来：外观换成空的，并且设为隐藏。

    两样都要：只隐藏，macOS 的快速查看照样画；只换成空外观，「预览」会给高亮、下划线、删除线自己画一份。
    附了话的不隐藏，还点得开；上面这三种在「预览」里会再盖一层，和以前一样。
    """
    from pypdf.generic import (  # noqa: WPS433
        ArrayObject,
        DictionaryObject,
        FloatObject,
        NameObject,
        NumberObject,
        StreamObject,
    )

    empty = StreamObject()
    empty[NameObject("/Type")] = NameObject("/XObject")
    empty[NameObject("/Subtype")] = NameObject("/Form")
    empty[NameObject("/BBox")] = ArrayObject([FloatObject(v) for v in (0, 0, 1, 1)])
    empty[NameObject("/Resources")] = DictionaryObject()
    ref = writer._add_object(empty)
    normal = _get(_get(item, "/AP"), "/N")
    if isinstance(normal, DictionaryObject) and not isinstance(normal, StreamObject):
        # 勾选框的状态名就写在这里，留着，填的数据才说得清
        normal = DictionaryObject({NameObject(state): ref for state in normal})
        ref = normal
    item[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ref})
    if not keep_visible:
        item[NameObject("/F")] = NumberObject(int(_get(item, "/F") or 0) | _HIDDEN)
        popup = _get(item, "/Popup")
        if isinstance(popup, DictionaryObject):
            popup[NameObject("/F")] = NumberObject(int(_get(popup, "/F") or 0) | _HIDDEN)
