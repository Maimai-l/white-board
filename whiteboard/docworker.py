"""读 PDF 的子进程：所有用到 pdfium 的代码都在这里，应用自己的进程里不加载它。

有的 PDF 会让 pdfium 崩溃、卡死或者吃光内存（docs/backlog/033-silent-data-loss.md 的 B1）。和应用在同一个进程里时，
应用跟着退出，还没保存的笔迹就丢了。放在子进程里，坏的只是这一次调用。

一个子进程只有一个线程碰 pdfium，一次做一件：pdfium 不是线程安全的，两个线程同时用会崩。
启动、限时、限内存、重开都在 ``docproc``，那边也写着两边怎么说话。

``OPS`` 里是能做的事。每个函数的第一个参数是 :class:`Task`：画的图、做到第几页都从它交出去，
返回值是能写成 JSON 的东西。出错抛 :class:`DocError`（消息给用户看），别的异常当成没料到的错。
"""

from __future__ import annotations

import ctypes
import json
import logging
import math
import mmap
import os
import select
import signal
import socket
import struct
import sys
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import inkpdf, pagerules, pictureworker

log = logging.getLogger(__name__)

FLAG = "--pdf-worker"  # run.py 看到它就跑 main()，不启动应用。后面是套接字的编号、闲多少秒就退出
HEADER = struct.Struct("!II")  # 每条消息开头：JSON 多长、后面跟的数据多长
CRASHES = ("SIGSEGV", "SIGBUS", "SIGILL", "SIGTRAP", "SIGABRT", "SIGFPE")

# 量正文字号时只认这个范围里的字号（pt），页码、上标和大标题不会占多数，夹一下防止怪数
MIN_TEXT_PT = 5.0
MAX_TEXT_PT = 40.0
# 照旁边的字定字号时认的范围（pt）：大标题也算
MIN_NEAR_PT = 4.0
MAX_NEAR_PT = 200.0
SLANTED = 0.3  # 字歪得比这个多（正切），就不当成一行正着的字
UNDERSCORES = (ord("_"), ord("＿"))
DOTS = (ord("."), ord("…"), ord("．"), ord("·"), ord("‧"))  # 很多卷子的横线是一长串句点
MAX_LINES = 5000  # 一页最多交这么多段。最密的税表 700 段，图纸、地图上的字可能有几万段
# 扫描页估行高时把页面渲染成多宽（像素）：够分出行，又快
SCAN_WIDTH = 600


class DocError(RuntimeError):
    """打不开文档时抛出，调用方负责转成给用户看的提示。"""


def _pdfium():
    try:
        import pypdfium2  # noqa: WPS433
    except ImportError as exc:  # pragma: no cover - 取决于运行环境
        raise DocError("缺少 pypdfium2，无法打开 PDF") from exc
    return pypdfium2


# ------------------------------------------------------------------ 一次调用


class Task:
    """一次调用交出去的东西。``send`` 把一条消息发给应用；图画在共享内存里，``fd`` 是它的描述符。"""

    def __init__(self, send: Callable[[Dict[str, Any]], None]):
        self._send = send
        self.fd: Optional[int] = None

    def at(self, page: int) -> None:
        """开始做原件的第几页（从 0 起）：应用从这时重新计时，出事时知道是哪一页。"""
        self._send({"at": page})

    def give(self, value: Any) -> None:
        """先交出去一部分结果：后面的页出事了，前面的还在。"""
        self._send({"got": value})

    def draw(self, page, scale: float, **options: Any) -> Dict[str, Any]:
        """把一页画到共享内存里，返回这张图的样子。应用直接从那块内存读，不经过管道。"""
        bitmap = page.render(scale=scale, bitmap_maker=self._bitmap, **options)
        try:
            return {"size": [bitmap.width, bitmap.height], "stride": bitmap.stride, "mode": bitmap.mode}
        finally:
            bitmap.close()

    def _bitmap(self, width: int, height: int, **kind: Any):
        from pypdfium2 import PdfBitmap  # noqa: WPS433
        from pypdfium2.internal import BitmapTypeToNChannels  # noqa: WPS433

        size = width * height * BitmapTypeToNChannels[kind["format"]]
        self.fd = _shared_memory(size)
        buffer = (ctypes.c_ubyte * size).from_buffer(mmap.mmap(self.fd, size))
        return PdfBitmap.new_native(width, height, buffer=buffer, **kind)


def _shared_memory(size: int) -> int:
    """一块没有名字的共享内存，返回描述符：两边都关掉以后系统就收回，进程被杀也不会留下。"""
    if hasattr(os, "memfd_create"):
        fd = os.memfd_create("whiteboard-page")
    else:
        # macOS。用 multiprocessing.shared_memory 会另外拉起一个跟踪进程，所以直接用它底下的
        import _posixshmem  # noqa: WPS433

        name = f"/whiteboard-{os.getpid()}"
        fd = _posixshmem.shm_open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL, mode=0o600)
        _posixshmem.shm_unlink(name)
    os.ftruncate(fd, size)
    return fd


# ---------------------------------------------------------------- 打开页面


def open_page(pdf, index: int):
    """同 :func:`_open_page`，不管改没改过。"""
    return _open_page(pdf, index)[0]


def _open_page(pdf, index: int) -> Tuple[Any, bool]:
    """打开 PDF 的一页（pypdfium2 的页面，用完要关）。显示页面的地方都走这里。

    pdfium 认为什么都看不到的页（CropBox 整个在 MediaBox 外面，大小是 0），或者大得放不进白板的页，
    改成显示整个 MediaBox，再不行就是 Letter：一页写坏了不能让整份 PDF 导不进来。
    规则和导出用的 ``inkpdf.page_box`` 一样。返回 ``(页面, 有没有改成显示整页)``。

    一次打开里一页只打开一次：对象编号撞了的文件，pdfium 第二次打开同一页会失败。
    """
    page = pdf[index]
    repaired = not inkpdf.usable_size(*page.get_size())
    if repaired:
        page.set_cropbox(-1e9, -1e9, 1e9, 1e9)  # pdfium 会和 MediaBox（包括继承来的）取交集，剩下的就是 MediaBox
        if not inkpdf.usable_size(*page.get_size()):
            page.set_mediabox(*inkpdf.DEFAULT_BOX)
    return page, repaired


@contextmanager
def shown_page(path: str | Path, index: int):
    """打开 PDF 的一页来画（pypdfium2 的页面），用完自己关。屏幕、缩略图和导出的图片都从这里拿页面。

    表单里已经填好的内容也会画出来。pdfium 要先建好表单环境才画表单域，建的时候会把整份文件的表单域都过一遍，
    所以只在这一页真有表单域时才建：别的页、没有表单的 PDF 都不多花时间。表单写坏了建不起来，就照没有表单的画。
    """
    pdfium = _pdfium()
    pdf = pdfium.PdfDocument(str(path))
    try:
        if index < 0 or index >= len(pdf):
            raise DocError("页码超出范围")
        page = open_page(pdf, index)
        try:
            if _has_fields(pdf, page):
                # 表单环境要在打开页面之前建，重新打开一次
                page.close()
                pdf.close()
                pdf = _open_with_forms(path)
                page = open_page(pdf, index)
            yield page
        finally:
            page.close()  # 页面当场关，不留给垃圾回收（见 probe）
    finally:
        pdf.close()


def _has_fields(pdf, page) -> bool:
    """这一页有没有表单域。"""
    import pypdfium2.raw as raw  # noqa: WPS433

    if pdf.get_formtype() == raw.FORMTYPE_NONE:
        return False
    for number in range(raw.FPDFPage_GetAnnotCount(page)):
        annot = raw.FPDFPage_GetAnnot(page, number)
        if not annot:
            continue
        try:
            if raw.FPDFAnnot_GetSubtype(annot) == raw.FPDF_ANNOT_WIDGET:
                return True
        finally:
            raw.FPDFPage_CloseAnnot(annot)
    return False


def _open_with_forms(path: str | Path):
    pdfium = _pdfium()
    # 每开一份 XFA 表单 pypdfium2 都记一行「没有编译 XFA」，每翻一页一行；这种表单里普通的那一份照样画
    logging.getLogger("pypdfium2._helpers.document").setLevel(logging.ERROR)
    pdf = pdfium.PdfDocument(str(path))
    try:
        pdf.init_forms()
    except Exception as exc:  # noqa: BLE001 - pdfium 的异常类型不稳定
        log.warning("docs.shown_page：%s 的表单读不了，填好的内容画不出来：%r", Path(path).name, exc)
        pdf.close()
        pdf = pdfium.PdfDocument(str(path))
    return pdf


# ------------------------------------------------------------------ 能做的事


def probe(task: Task, path: str, most: int) -> Dict[str, Any]:
    """页数和前 ``most`` 页的尺寸；``repaired`` 是改成显示整页的那几页（:func:`_open_page`）。"""
    pdfium = _pdfium()
    try:
        pdf = pdfium.PdfDocument(path)
    except Exception as exc:  # pdfium 的异常类型不稳定
        raise DocError("PDF 打不开，可能已加密或损坏") from exc
    try:
        count = len(pdf)
        if count < 1:
            raise DocError("PDF 里没有页面")
        pages = []
        repaired = []
        for index in range(min(count, most)):
            task.at(index)
            # 每一页用完当场关掉，不留给垃圾回收：pypdfium2 关文档时要遍历它
            # 名下的页面，回收要是恰好在遍历中途把某一页收走，就会抛
            # 「Set changed size during iteration」，导入随机失败
            try:
                page, changed = _open_page(pdf, index)
            except Exception as exc:  # noqa: BLE001 - pdfium 的异常类型不稳定
                log.warning("docs.probe：%s 第 %d 页打不开：%r", Path(path).name, index + 1, exc)
                raise DocError(f"PDF 第 {index + 1} 页读不出来，可能已损坏") from exc
            if changed:
                repaired.append(index)
            try:
                width, height = page.get_size()
            finally:
                page.close()
            pages.append([round(float(width), 2), round(float(height), 2)])
    finally:
        pdf.close()
    return {"count": count, "pages": pages, "repaired": repaired}


# JPEG 最高 65535 像素。更高的页压缩不了，画出来又要好几 GB 内存
MAX_VIEW_HEIGHT = 65_000


def view(task: Task, path: str, page: int, width: int) -> Dict[str, Any]:
    """画一页，宽 ``width`` 像素：屏幕上的页面、缩略图。"""
    task.at(page)
    with shown_page(path, page) as opened:
        across, down = opened.get_size()
        scale = width / max(1.0, float(across))
        if down * scale > MAX_VIEW_HEIGHT:
            raise DocError(f"PDF 第 {page + 1} 页太长，画不出来")
        return task.draw(opened, scale)


def picture(task: Task, path: str, page: int, scale: float) -> Dict[str, Any]:
    """画一页，每 pt ``scale`` 个像素：导出 PNG。"""
    task.at(page)
    with shown_page(path, page) as opened:
        return task.draw(opened, scale)


def ink(task: Task, blob: bytes, scale: float) -> Dict[str, Any]:
    """把一份 PDF（只有墨迹的一页）的第一页画在透明底上。"""
    pdf = _pdfium().PdfDocument(blob)
    try:
        page = pdf[0]
        try:
            return task.draw(page, scale, fill_color=(0, 0, 0, 0), may_draw_forms=False)
        finally:
            page.close()
    finally:
        pdf.close()


def text_sizes(task: Task, path: str, pages: Sequence[int]) -> None:
    """原件这几页正文的字号和右边缘 ``[字号, 右边缘]``（pt，没有的是 None），量出一页交一页。"""
    pdf = _pdfium().PdfDocument(path)
    try:
        for index in pages:
            task.at(index)
            task.give(_page_text(pdf, index) if 0 <= index < len(pdf) else [None, None])
    finally:
        pdf.close()


def _page_text(pdf, index: int) -> List[Optional[float]]:
    page = open_page(pdf, index)
    try:
        chars = _chars(page)
        size = _mode_size([char.size for char in chars])
        width = float(page.get_size()[0])
        if size is not None:
            return [size, _body_right(chars, width)]
        pt_width = max(1.0, width)
        bitmap = page.render(scale=SCAN_WIDTH / pt_width)
        try:
            image = bitmap.to_pil().copy()
        finally:
            bitmap.close()
        pixels = scan_text_size(image)
        return [round(pixels * pt_width / image.width * 2) / 2 if pixels else None, None]
    finally:
        page.close()


class Char(NamedTuple):
    """文字层里看得见的一个字，位置按屏幕上看到的页面算（pt，从左上角量，旋转、裁剪都算进去了）。"""

    left: float
    right: float
    base: float  # 基线的 y
    size: float  # 字号乘上变换：Word 和很多表单写成 1 号字再放大
    upright: bool  # 在屏幕上是正着的，不是竖着、斜着写的
    ink: Optional[float] = None  # 下划线符号、排成一长串的点画在哪个 y 上；别的字是 None
    code: int = 0


def _seen_from(page) -> pagerules.Matrix:
    """页面坐标到屏幕上看到的页面（pt，从左上角量，y 朝下）的变换，写法和 PDF 的矩阵一样 ``(a, b, c, d, e, f)``。

    pdfium 只给换算好的整数点，用三个点求出系数，之后自己算。"""
    import pypdfium2.raw as raw  # noqa: WPS433

    width, height = (round(side * 100) for side in page.get_size())
    seen = []
    for x, y in ((0, 0), (1000, 0), (0, 1000)):
        at = (ctypes.c_int(), ctypes.c_int())
        raw.FPDF_PageToDevice(page, 0, 0, width, height, 0, x, y, *at)
        seen.append((at[0].value / 100, at[1].value / 100))
    (x0, y0), across, up = seen
    return (across[0] - x0) / 1000, (across[1] - y0) / 1000, (up[0] - x0) / 1000, (up[1] - y0) / 1000, x0, y0


def _chars(page) -> List[Char]:
    import pypdfium2.raw as raw  # noqa: WPS433

    ax, ay, ux, uy, x0, y0 = _seen_from(page)
    out: List[Char] = []
    box = [ctypes.c_double() for _ in range(4)]
    origin = [ctypes.c_double() for _ in range(2)]
    matrix = raw.FS_MATRIX()
    piece, size, upright = None, 0.0, True
    text = page.get_textpage()
    try:
        for i in range(text.count_chars()):
            code = raw.FPDFText_GetUnicode(text.raw, i)
            if code <= 32:
                continue
            owner = raw.FPDFText_GetTextObject(text.raw, i)
            here = ctypes.addressof(owner.contents) if owner else None
            if here is None or here != piece:  # 同一段文字的字号、方向都一样，只问一次
                piece = here
                size = float(raw.FPDFText_GetFontSize(text.raw, i))
                if raw.FPDFText_GetMatrix(text.raw, i, matrix):
                    tall = (matrix.c * ax + matrix.d * ux, matrix.c * ay + matrix.d * uy)  # 字往上的方向
                    size *= math.hypot(*tall)
                    upright = tall[1] < 0 and abs(tall[0]) <= SLANTED * -tall[1]
            if not raw.FPDFText_GetCharBox(text.raw, i, *box):
                continue
            left, right, bottom, top = (side.value for side in box)
            raw.FPDFText_GetCharOrigin(text.raw, i, *origin)
            ends = (x0 + left * ax + bottom * ux, x0 + right * ax + top * ux)
            base = y0 + origin[0].value * ay + origin[1].value * uy
            ink = None
            if code in UNDERSCORES:
                ink = y0 + (left + right) / 2 * ay + (bottom + top) / 2 * uy
                if not 0 <= ink - base <= 0.4 * size:  # 字体没写这个字多高
                    ink = base + 0.12 * size
            out.append(Char(min(ends), max(ends), base, size, upright, ink, code))
    finally:
        text.close()
    return out


def _with_dotted_lines(chars: Sequence[Char]) -> List[Char]:
    """一长串句点当成横线。后面跟着数字的是目录、税表里连到页码和编号的点，不算。"""
    out = list(chars)
    start = 0
    while start < len(out):
        end = start
        while end < len(out) and out[end].code in DOTS and abs(out[end].base - out[start].base) <= pagerules.LEVEL:
            end += 1
        if end > start and out[end - 1].right - out[start].left >= pagerules.MIN_LENGTH:
            after = out[end] if end < len(out) else None
            to_number = after and abs(after.base - out[start].base) <= after.size / 2 and chr(after.code).isdigit()
            if not to_number:
                out[start:end] = [char._replace(ink=char.base) for char in out[start:end]]
        start = max(end, start + 1)
    return out


def _strokes(page, seen: pagerules.Matrix) -> pagerules.Drawn:
    """页面上画出来的横线、竖线的每一小段。``seen``：页面坐标到看到的页面的变换。"""
    import pypdfium2.raw as raw  # noqa: WPS433

    out = pagerules.nothing(page.get_size())
    left = pagerules.MAX_SEGMENTS
    if raw.FPDFPage_CountObjects(page) > left:
        return out
    waiting = [(raw.FPDFPage_GetObject(page, i), seen, 0) for i in range(raw.FPDFPage_CountObjects(page))]
    while waiting:
        item, outer, depth = waiting.pop()
        kind = raw.FPDFPageObj_GetType(item)
        if kind == raw.FPDF_PAGEOBJ_FORM and depth < pagerules.MAX_DEPTH:
            inner = pagerules.times(_matrix_of(item), outer)
            count = raw.FPDFFormObj_CountObjects(item)
            if count > left:
                return pagerules.nothing(page.get_size())
            waiting += [(raw.FPDFFormObj_GetObject(item, i), inner, depth + 1) for i in range(count)]
        elif kind == raw.FPDF_PAGEOBJ_PATH:
            left -= raw.FPDFPath_CountSegments(item)
            if left < 0:  # 先数再读：一条路径就可能有几百万个点
                return pagerules.nothing(page.get_size())
            _read_path(item, pagerules.times(_matrix_of(item), outer), out)
        left -= 1
        if left < 0:
            return pagerules.nothing(page.get_size())
    return out


def _matrix_of(item) -> pagerules.Matrix:
    import pypdfium2.raw as raw  # noqa: WPS433

    m = raw.FS_MATRIX()
    raw.FPDFPageObj_GetMatrix(item, m)
    return m.a, m.b, m.c, m.d, m.e, m.f


def _visible(item, read) -> bool:
    """这个颜色看不看得见：白的、透明的不算。``read``：读描边或者填充颜色的函数。"""
    color = [ctypes.c_uint(0) for _ in range(4)]
    if not read(item, *color):
        return True
    *rgb, alpha = (part.value for part in color)
    return alpha > 12 and min(rgb) < 245


def _read_path(item, matrix: pagerules.Matrix, out: pagerules.Drawn) -> None:
    """一个路径对象，一条子路径一条子路径地交给 pagerules.add。"""
    import pypdfium2.raw as raw  # noqa: WPS433

    fill, stroke, width = ctypes.c_int(0), ctypes.c_int(0), ctypes.c_float(0)
    raw.FPDFPath_GetDrawMode(item, fill, stroke)
    raw.FPDFPageObj_GetStrokeWidth(item, width)
    a, b, c, d, e, f = matrix
    thin = width.value * abs(a * d - b * c) ** 0.5 <= pagerules.THIN
    filled = bool(fill.value) and _visible(item, raw.FPDFPageObj_GetFillColor)
    lined = bool(stroke.value) and thin and _visible(item, raw.FPDFPageObj_GetStrokeColor)
    if not (filled or lined):
        return
    x, y = ctypes.c_float(), ctypes.c_float()
    shape: List[Tuple[float, float]] = []
    curved = False
    for i in range(raw.FPDFPath_CountSegments(item)):
        part = raw.FPDFPath_GetPathSegment(item, i)
        kind = raw.FPDFPathSegment_GetType(part)
        raw.FPDFPathSegment_GetPoint(part, x, y)
        if kind == raw.FPDF_SEGMENT_MOVETO:
            pagerules.add(out, shape, filled, lined, curved)
            shape, curved = [], False
        curved = curved or kind == raw.FPDF_SEGMENT_BEZIERTO
        shape.append((x.value * a + y.value * c + e, x.value * b + y.value * d + f))
        if raw.FPDFPathSegment_GetClose(part) and len(shape) > 2:
            shape.append(shape[0])
    pagerules.add(out, shape, filled, lined, curved)


def _body_right(chars: Sequence[Char], width: float) -> Optional[float]:
    """这一页的字写到多靠右，离页面左边多少 pt。

    字占不到半页宽的（只有标题、几个题号）不算正文，返回 None：照它换行的话几个字就断一次。"""
    start = max(0.0, min(char.left for char in chars))
    end = min(width, max(char.right for char in chars))
    return round(end, 2) if end - start >= width / 2 else None


def page_marks(task: Task, path: str, page: int) -> Dict[str, List[List[float]]]:
    """这一页上原有的字和答题横线在哪里（pt，按看到的页面，从左上角量）。

    ``lines``：字，每段 ``[左, 右, 基线, 字号]``，一行里字号不同、隔得远的分开。
    ``rules``：横线，见 pagerules.find。"""
    empty: Dict[str, List[List[float]]] = {"lines": [], "rules": []}
    task.at(page)
    pdf = _pdfium().PdfDocument(path)
    try:
        if not 0 <= page < len(pdf):
            return empty
        opened = open_page(pdf, page)
        try:
            chars = _chars(opened)
            rules = _rules(opened, chars, Path(path).name, page)
        finally:
            opened.close()
    finally:
        pdf.close()
    lines = [[round(value, 1) for value in line[:4]] for line in _lines(chars)[:MAX_LINES]]
    return {"lines": lines, "rules": rules}


def _rules(opened, chars: Sequence[Char], name: str, page: int) -> List[List[float]]:
    """这一页的答题横线。找线出错不连累字的位置：当这一页没有横线。"""
    try:
        marked = _with_dotted_lines(chars)
        blanks = [(one.left, one.right, one.ink, one.size) for one in marked if one.upright and one.ink is not None]
        words = _lines([char for char in marked if char.ink is None])
        return pagerules.find(_strokes(opened, _seen_from(opened)), blanks, words)
    except Exception as exc:  # noqa: BLE001
        log.warning("docs.page_marks：%s 第 %d 页找不了横线：%r", name, page + 1, exc)
        return []


def _lines(chars: Sequence[Char]) -> List[List[float]]:
    """把字接成一段一段的 ``[左, 右, 基线, 字号, 几个字]``。"""
    runs: List[List[float]] = []
    last = None
    for char in chars:
        size = char.size
        if not (char.upright and MIN_NEAR_PT <= size <= MAX_NEAR_PT):
            last = None
            continue
        if (
            last
            and abs(size - last[3]) <= 0.05 * size
            and abs(char.base - last[2]) <= 0.1 * size
            and -size <= char.left - last[1] <= size
        ):
            last[0], last[1], last[4] = min(last[0], char.left), max(last[1], char.right), last[4] + 1
        else:
            last = [char.left, char.right, char.base, size, 1]
            runs.append(last)
    # 上标、脚注号、首字放大只有一两个字，算进挨着的那一段：不然点在句尾的上标旁边，打出来的字像上标那么小
    out: List[List[float]] = []
    for run in runs:
        prev = out[-1] if out else None
        if prev and (prev[4] < 3 or run[4] < 3):
            reach = max(prev[3], run[3])
            level = prev[2] - prev[3] < run[2] and run[2] - run[3] < prev[2]
            if level and -reach <= run[0] - prev[1] <= reach:
                main = prev if prev[4] >= run[4] else run
                out[-1] = [min(prev[0], run[0]), max(prev[1], run[1]), main[2], main[3], prev[4] + run[4]]
                continue
        out.append(run)
    return out


def _mode_size(sizes: Sequence[float]) -> Optional[float]:
    """出现最多的字号（按 0.5 pt 取整），没有就是 None。一样多时取小的（正文比标题多）。"""
    counts: Dict[float, int] = {}
    for size in sizes:
        if MIN_TEXT_PT <= size <= MAX_TEXT_PT:
            key = round(size * 2) / 2
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda item: (item[1], -item[0]))[0]


def scan_text_size(image) -> Optional[float]:
    """从页面图像估正文字号（单位：图像的像素）：一行一行数黑点，连续有字的行是一行字，
    行的高度取中位数，字号大约是字高除以 0.85（汉字大约占字号的八九成）。估不出来返回 None。"""
    gray = image.convert("L")
    width, height = gray.size
    data = gray.tobytes()
    threshold = max(2, width // 200)  # 一行里至少这么多个黑点才算有字
    inked = []
    for y in range(height):
        row = data[y * width : (y + 1) * width]
        inked.append(sum(1 for value in row if value < 128) >= threshold)
    runs = []
    start = None
    for y, on in enumerate(inked + [False]):
        if on and start is None:
            start = y
        elif not on and start is not None:
            runs.append(y - start)
            start = None
    runs = [run for run in runs if 4 <= run <= height // 12]
    if len(runs) < 3:
        return None
    runs.sort()
    return runs[len(runs) // 2] / 0.85


def redraw(task: Task, path: str, pages: Sequence[int], out: str) -> None:
    """建好表单环境、打开这几页，再存成 ``out``：表单域的外观就换成了 pdfium 按填的值画的。"""
    import pypdfium2.raw as raw  # noqa: WPS433

    pdf = _open_with_forms(path)
    try:
        opened = []
        try:
            for index in pages:
                task.at(index)
                opened.append(pdf[index])
            with open(out, "wb") as handle:
                pdf.save(handle, flags=raw.FPDF_REMOVE_SECURITY)
        finally:
            for page in opened:
                page.close()
    finally:
        pdf.close()


def compare(task: Task, path: str, written: str, pairs: Sequence[Tuple[int, int, bool]]) -> Dict[str, Any]:
    """原件和导出的 PDF 里对应的页各是怎么显示的。

    ``pairs`` 每一项是 ``(原件的页, 导出的页, 细看)``：细看的比看到哪一块和朝向，别的只比大小，不用把整页读进来。
    返回导出的 PDF 有几页，和每一对的 ``[原件的, 导出的]``；碰到导出的 PDF 里没有的页就停下。
    """
    pdfium = _pdfium()
    before = pdfium.PdfDocument(path)
    try:
        after = pdfium.PdfDocument(written)
        try:
            views = []
            for source, index, closely in pairs:
                task.at(source)
                if index >= len(after):
                    break
                if closely or not inkpdf.usable_size(*before.get_page_size(source)):
                    views.append([_page_view(before, source), _page_view(after, index)])
                else:
                    views.append([before.get_page_size(source), after.get_page_size(index)])
            return {"count": len(after), "views": views}
        finally:
            after.close()
    finally:
        before.close()


def _page_view(pdf, index: int) -> Tuple[float, ...]:
    """pdfium 怎么显示这一页：看到哪一块（左、下、右、上）和转多少度。"""
    page = open_page(pdf, index)
    try:
        return (*page.get_bbox(), page.get_rotation())
    finally:
        page.close()


OPS: Dict[str, Callable[..., Any]] = {
    operation.__name__: operation
    for operation in (probe, view, picture, ink, text_sizes, page_marks, redraw, compare, *pictureworker.OPS)
}


# ------------------------------------------------------------------ 进程


def send(sock: socket.socket, message: Dict[str, Any], blob: bytes = b"", fd: Optional[int] = None) -> None:
    text = json.dumps(message, ensure_ascii=False).encode("utf-8", "surrogatepass")
    head = HEADER.pack(len(text), len(blob)) + text
    if fd is not None:
        socket.send_fds(sock, [head[:1]], [fd])  # 描述符跟着第一个字节走
        head = head[1:]
    sock.sendall(head)
    if blob:
        sock.sendall(blob)


def receive(sock: socket.socket) -> Optional[Tuple[Dict[str, Any], bytes, Optional[int]]]:
    """一条消息：``(内容, 跟着的数据, 描述符)``；对方关掉了返回 None。"""
    first, fds, _flags, _address = socket.recv_fds(sock, 1, 1)
    if not first:
        return None
    rest = _exactly(sock, HEADER.size - 1)
    text_size, blob_size = HEADER.unpack(first + rest)
    message = json.loads(_exactly(sock, text_size).decode("utf-8", "surrogatepass"))
    return message, _exactly(sock, blob_size), fds[0] if fds else None


def _exactly(sock: socket.socket, size: int) -> bytes:
    data = bytearray(size)
    view, done = memoryview(data), 0
    while done < size:
        count = sock.recv_into(view[done:])
        if not count:
            raise EOFError("话说到一半对方不在了")
        done += count
    return bytes(data)


class _Forward(logging.Handler):
    """子进程的日志交给应用去写：两个进程写同一个日志文件，轮换时会互相盖掉。"""

    def __init__(self, sock: socket.socket):
        super().__init__()
        self._sock = sock

    def emit(self, record: logging.LogRecord) -> None:
        send(self._sock, {"log": [record.name, record.levelno, record.getMessage()]})


def main() -> None:
    try:
        fd, idle = int(sys.argv[2]), float(sys.argv[3])
        sock = socket.socket(fileno=fd)
    except (IndexError, ValueError, OSError):
        raise SystemExit(f"{FLAG} 由应用自己启动，读 PDF 用，不能单独运行。启动白板时去掉这个参数") from None
    _live_and_die_with_the_app()
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = [_Forward(sock)]
    try:
        _pdfium()  # 先加载好，第一次调用不用等
    except DocError as exc:
        log.error("docworker：%s", exc)
    send(sock, {"ready": os.getpid()})
    waiting = select.poll()
    waiting.register(sock, select.POLLIN)
    while waiting.poll(idle * 1000):
        try:
            request = receive(sock)
        except (OSError, EOFError):  # 忽略：应用不在了，跟着退出
            request = None
        if request is None:
            break
        _answer(sock, *request[:2])
    os._exit(0)


def _answer(sock: socket.socket, request: Dict[str, Any], blob: bytes) -> None:
    send(sock, {"taken": True})  # 在这之前没了的，应用换一个子进程重做，不算这份文件的错
    task = Task(lambda message: send(sock, message))
    args = request["args"]
    if blob:
        args["blob"] = blob
    try:
        reply = {"done": OPS[request["op"]](task, **args)}
    except DocError as exc:
        reply = {"refused": str(exc)}
    except Exception as exc:  # noqa: BLE001 - 不管什么错都交给应用，它来记日志
        reply = {"error": repr(exc), "trace": traceback.format_exc()}
    send(sock, reply, fd=task.fd if "done" in reply else None)
    if task.fd is not None:
        os.close(task.fd)


def _live_and_die_with_the_app() -> None:
    """应用退出、被强制结束、崩溃时，这个进程跟着退出；这个进程崩溃时不惊动用户。"""
    # 在终端里按 Ctrl+C，信号会发给两个进程；应用还要存盘，由它来决定这里什么时候结束
    signal.signal(signal.SIGINT, signal.SIG_IGN)

    def follow() -> None:
        # 标准输入是一根管道，另一头只有应用拿着：应用没了就读到结尾。正在 pdfium 里也一样，ctypes 调用时放开了 GIL
        while os.read(0, 1):
            pass
        os._exit(0)

    threading.Thread(target=follow, name="follow-app", daemon=True).start()
    try:
        import resource  # noqa: WPS433

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, ValueError, OSError) as exc:
        print(f"docworker：关不掉崩溃时的内存转储：{exc}", file=sys.stderr)
    if sys.platform == "darwin":
        _crash_quietly()


def _crash_quietly() -> None:
    """macOS 上崩溃的进程会留下崩溃报告，可执行文件又在应用的包里，系统会当成「白板」意外退出告诉用户。

    把那几个信号的处理函数换成 C 库的 ``_exit``：退出码就是信号的编号，应用据此记日志。Python 自己的信号处理
    用不了，它要等 C 函数返回。栈溢出时原来的栈上放不下处理函数，所以要用 faulthandler 备好的那一段。
    """
    import faulthandler  # noqa: WPS433

    class Action(ctypes.Structure):  # <sys/signal.h> 的 struct sigaction
        _fields_ = [("handler", ctypes.c_void_p), ("mask", ctypes.c_uint32), ("flags", ctypes.c_int)]

    faulthandler.enable(file=2)
    libc = ctypes.CDLL(None, use_errno=True)
    action = Action(ctypes.cast(libc._exit, ctypes.c_void_p).value, 0, 0x0001)  # SA_ONSTACK
    for name in CRASHES:
        if libc.sigaction(int(getattr(signal, name)), ctypes.byref(action), None):
            print(f"docworker：换不了 {name} 的处理函数：{ctypes.get_errno()}", file=sys.stderr)
