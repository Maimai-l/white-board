"""文档板（beta）：在 PDF / 图片上直接写批注。

原件按位复制进数据目录的 ``docs/`` 里，之后只读不改；笔迹照旧是矢量，
存在白板自己的 ``.wbz`` 里。导出时才把两者合到一起：

* PDF —— 笔迹编成新的内容流追加到原页面上，原始内容流不重写，
  所以体积只增加笔迹本身（实测每笔三四百字节）。
* 图片 —— 笔迹按原分辨率栅格化后叠上去，JPEG 复用原来的量化表重编码，
  体积同样不会明显变大。

页面在世界坐标里自上而下排列，页宽居中对齐，页与页之间留 ``PAGE_GAP``。

读原件、画页面用的是 pdfium。它在子进程里跑（``docworker``），这里只通过 ``docproc.call`` 用它：
有的 PDF 会让它崩溃、卡死，应用不能跟着退出。
"""

from __future__ import annotations

import io
import logging
import math
import threading
import zlib
from collections import Counter, OrderedDict
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from inksync.storage import atomic_write

from . import annots, docproc, inkpdf, inkraster, pagecontent, pdfcopy, pdfpages, picturepdf
from .docworker import SCAN_WIDTH, DocError, scan_text_size

log = logging.getLogger(__name__)

MAX_CONTENT = 256 << 20  # 一段内容流解开以后最多这么大（字节）；再大的不看里面，整个包起来

PAGE_GAP = 24.0
MAX_PAGES = 400
MIN_RENDER_WIDTH = 160
MAX_RENDER_WIDTH = 2600
PDF_SUFFIXES = {".pdf"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
SUFFIXES = PDF_SUFFIXES | IMAGE_SUFFIXES
HEIC_SUFFIXES = {".heic", ".heif"}  # iPhone 的照片：导入时转换成 JPEG 再存（store.py 的 _original）
IMPORT_SUFFIXES = SUFFIXES | HEIC_SUFFIXES


def _pil():
    try:
        from PIL import Image  # noqa: WPS433
    except ImportError as exc:  # pragma: no cover
        raise DocError("缺少 Pillow，无法打开图片") from exc
    return Image


def _pypdf():
    try:
        import pypdf  # noqa: WPS433
    except ImportError as exc:  # pragma: no cover
        raise DocError("缺少 pypdf，无法导出 PDF") from exc
    if not hasattr(pypdf, "apply_configuration"):  # 7.0 才有。从源码运行、更新以后没有重装依赖
        log.warning("docs._pypdf：pypdf %s 太旧，要 requirements.txt 里写的版本", pypdf.__version__)
        raise DocError("pypdf 版本过旧，无法导出 PDF。重新运行 pip install -r requirements.txt 后再试")
    return pypdf


def kind_of(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in PDF_SUFFIXES:
        return "pdf"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    raise DocError(f"不支持的文件类型：{suffix or '无扩展名'}")


# ---------------------------------------------------------------- 读取信息


def probe(path: str | Path, limit: int = MAX_PAGES) -> Dict[str, Any]:
    """读出页数与每页尺寸（PDF 用 pt，图片用像素）。最多读 ``limit`` 页，``total`` 是一共几页。

    有按页面框什么都看不到、改成显示整页的（``docworker.open_page``），``repaired`` 列出是哪几页（从 0 起）。"""
    path = Path(path)
    if not path.exists():
        raise DocError("文件不存在")
    doc_type = kind_of(path)
    if doc_type == "pdf":
        read = docproc.call("probe", path, remember=False, most=limit).value
        count, pages, repaired = read["count"], read["pages"], read["repaired"]
    else:
        Image = _pil()
        try:
            with Image.open(path) as img:
                pages = [[float(img.width), float(img.height)]]
        except Exception as exc:
            raise DocError("图片打不开，可能格式不支持") from exc
    info = {"type": doc_type, "name": path.name, "ext": path.suffix.lower(), "pages": pages}
    if doc_type == "pdf" and repaired:
        log.warning(
            "docs.probe：%s 第 %s 页的页面框写坏了，按规范什么都看不到，改成显示整页",
            path.name,
            "、".join(str(index + 1) for index in repaired),
        )
        info["repaired"] = repaired  # 从 0 起的原件页码，给界面告诉用户是哪几页；不存进白板
    total = count if doc_type == "pdf" else 1
    if total > len(pages):
        log.warning("docs.probe：%s 有 %d 页，只导入前 %d 页", path.name, total, len(pages))
    # total 是原件一共有几页（超过 MAX_PAGES 时比 pages 多），导入的接口据此告诉用户
    return {**info, "total": total}


def layout(pages: Sequence[Sequence[float]], gap: float = PAGE_GAP) -> List[Dict[str, float]]:
    """把页面自上而下排好，横向按最宽的一页居中。"""
    if not pages:
        return []
    widest = max(float(p[0]) for p in pages)
    boxes: List[Dict[str, float]] = []
    y = 0.0
    for page in pages:
        width, height = float(page[0]), float(page[1])
        boxes.append({"x": (widest - width) / 2, "y": y, "w": width, "h": height})
        y += height + gap
    return boxes


def doc_of(meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """文档板的原件信息（1.1 在 ``data.doc``，1.0.x 在 ``doc``）；不是文档板时返回 None。"""
    from . import models

    doc = models.doc_of(meta)
    if doc is None and isinstance(meta, dict):
        doc = meta.get("doc") if isinstance(meta.get("doc"), dict) and meta["doc"].get("pages") else None
    return doc


def bounds(meta: Dict[str, Any]) -> Optional[Dict[str, float]]:
    """文档板的可书写范围（世界坐标）。"""
    doc = doc_of(meta)
    if not doc:
        return None
    boxes = layout(doc["pages"])
    widest = max(box["w"] for box in boxes)
    last = boxes[-1]
    return {"x0": 0.0, "x1": widest, "y0": 0.0, "y1": last["y"] + last["h"]}


# ------------------------------------------------------------------ 渲染


def render_page(path: str | Path, index: int, width: int) -> Tuple[bytes, str]:
    """渲染某一页成位图，返回 ``(字节, content-type)``。"""
    path = Path(path)
    width = max(MIN_RENDER_WIDTH, min(MAX_RENDER_WIDTH, int(width)))
    Image = _pil()
    if kind_of(path) == "pdf":
        image = docproc.call("view", path, index, width=width).pixels.image()
        return _encode(image, "jpeg")

    if index != 0:
        raise DocError("页码超出范围")
    with Image.open(path) as source:
        source.load()
        has_alpha = source.mode in ("RGBA", "LA", "PA") or "transparency" in source.info
        image = source.convert("RGBA" if has_alpha else "RGB")
        profile = _profile_of(source)
        if image.width != width:
            height = max(1, round(image.height * width / image.width))
            image = image.resize((width, height), Image.LANCZOS)
    return _encode(image, "png" if has_alpha else "jpeg", profile)


def _profile_of(source) -> Dict[str, Any]:
    """存图时要带上的颜色描述文件：iPhone 的照片是 Display P3，丢了它颜色会变淡。"""
    data = source.info.get("icc_profile")
    return {"icc_profile": data} if data and source.mode in ("RGB", "RGBA") else {}


def stand_upright(path: str | Path) -> None:
    """手机照片常常横着存，另写一行「看的时候转 90 度」（EXIF 的方向）。导入时照它转正、存回去：
    页面大小、屏幕上和导出时就都是正的，不用各处再转。本来就是正的、不是图片的不动。"""
    path = Path(path)
    if kind_of(path) != "image":
        return
    Image = _pil()
    from PIL import ImageOps  # noqa: WPS433

    try:
        with Image.open(path) as source:
            turn = source.getexif().get(0x0112, 1)
            if source.format not in ("JPEG", "PNG", "WEBP") or turn not in range(2, 9):
                return
            source.load()
            kept: Dict[str, Any] = dict(_profile_of(source))
            if source.format == "JPEG":
                kept["qtables"] = source.quantization
            elif source.format == "WEBP":
                kept["lossless"] = True
            image = ImageOps.exif_transpose(source)
            if image.info.get("exif"):
                kept["exif"] = image.info["exif"]
            buffer = io.BytesIO()
            image.save(buffer, source.format, **kept)
    except Exception as exc:  # noqa: BLE001 - 转不了就照存着的样子导入，读不出来的由 probe 报错
        log.warning("docs.stand_upright：%s 没能转正，照原样导入：%r", path.name, exc)
        return
    atomic_write(path, buffer.getvalue())
    log.info("docs.stand_upright：%s 记着方向 %s，转正了", path.name, turn)


# 画好的页图留着这么多字节：两台设备看同一块板时，第二台要的同一张图不用再画（清楚的一张要 0.1 秒）。
# 一张清楚的 A4 约 0.7–1.2 MB，够留五十张上下。
PAGE_CACHE_BYTES = 64 * 1024 * 1024
_page_cache: "OrderedDict[tuple, Tuple[bytes, str]]" = OrderedDict()
_page_cache_lock = threading.Lock()


def cached_page(path: str | Path, index: int, width: int) -> Tuple[bytes, str]:
    """和 :func:`render_page` 一样，但画过的留着，按最近用过的先后淘汰。"""
    path = Path(path)
    try:
        stat = path.stat()
    except OSError as exc:
        raise DocError("文件不存在") from exc
    key = (str(path), stat.st_mtime_ns, stat.st_size, index, width)
    with _page_cache_lock:
        found = _page_cache.get(key)
        if found is not None:
            _page_cache.move_to_end(key)
            return found
    made = render_page(path, index, width)
    with _page_cache_lock:
        _page_cache[key] = made
        _page_cache.move_to_end(key)
        while len(_page_cache) > 1 and sum(len(body) for body, _ in _page_cache.values()) > PAGE_CACHE_BYTES:
            _page_cache.popitem(last=False)
    return made


TEXT_LIMIT = 10.0  # 量字号一页最多这么多秒：量不出来新文字框按缩放定字号，不值得多等
MAX_BAD_TEXT_PAGES = 3  # 这么多页让子进程没了，后面的就不量了


class PageText(NamedTuple):
    """一页的正文，世界单位（PDF 是 pt，图片是像素）。"""

    size: Optional[float] = None  # 字号
    right: Optional[float] = None  # 写到离页面左边多远；没有文字层、字只占窄窄一条的是 None


def page_texts(path: str | Path, indices: Sequence[Optional[int]]) -> List[PageText]:
    """文档板每一页正文的字号和右边缘：新文字框照它们定默认字号、写到哪里换行。

    ``indices`` 是白板上每页对应原件的页码（空白页是 None）。PDF 先看文字层里出现最多的字号；
    没有文字层的页（扫描件）和图片按行高估。量不出来的页是 None。"""
    path = Path(path)
    out = [PageText()] * len(indices)
    if kind_of(path) == "pdf":
        slots = [slot for slot, index in enumerate(indices) if index is not None]
        for _ in range(MAX_BAD_TEXT_PAGES + 1):
            pages = [indices[slot] for slot in slots]
            try:
                sizes = docproc.call("text_sizes", path, remember=False, limit=TEXT_LIMIT, pages=pages).got
            except docproc.WorkerGone as exc:
                if exc.why in ("start", "cancelled"):
                    break
                sizes = exc.got
            for slot, (size, right) in zip(slots, sizes):
                out[slot] = PageText(size, right)
            slots = slots[len(sizes) + 1 :]  # 没量完的话，正在量的那一页跳过，后面的接着量
            if not slots:
                break
        return out
    Image = _pil()
    with Image.open(path) as source:
        source.load()
        scale = SCAN_WIDTH / max(1, source.width)
        small = source.convert("RGB").resize((SCAN_WIDTH, max(1, round(source.height * scale))))
    pixels = scan_text_size(small)
    for slot, index in enumerate(indices):
        if index == 0 and pixels:
            out[slot] = PageText(round(pixels / scale))
    return out


def page_marks(path: str | Path, index: int) -> Dict[str, List[List[float]]]:
    """原件第 ``index`` 页上的字和答题横线在哪里，世界单位，从页面左上角量。

    ``lines`` 是 ``[[左, 右, 基线, 字号], ...]``：新文字框照点的地方旁边的字定字号。
    ``rules`` 是 ``[[左, 右, y, y, ...], ...]``：间隔相同的几条横线是一项，单独一条也是一项；字坐在线上。
    没有文字层的页（扫描件）、图片是空的：从画面上估不准，试的结果见 docs/backlog/024-form-field-detection.md。"""
    if kind_of(Path(path)) != "pdf":
        return {"lines": [], "rules": []}
    return docproc.call("page_marks", path, index, remember=False, limit=TEXT_LIMIT).value


def _encode(image, fmt: str, profile: Optional[Dict[str, Any]] = None) -> Tuple[bytes, str]:
    kept = profile or {}
    buffer = io.BytesIO()
    if fmt == "png":
        image.save(buffer, "PNG", optimize=True, **kept)
        return buffer.getvalue(), "image/png"
    # 不开 optimize：清楚的一张要多花 20 ms（一共 110 ms 左右），只小 5%；这时翻页的人在等
    image.save(buffer, "JPEG", quality=82, progressive=False, **kept)
    return buffer.getvalue(), "image/jpeg"


# ------------------------------------------------------------------ 导出


def _stroke_center(stroke: Dict[str, Any]) -> Tuple[float, float]:
    flat = stroke.get("p") or []
    if not flat:
        return (0.0, 0.0)
    xs = flat[0::3]
    ys = flat[1::3]
    return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)


def group_by_page(strokes: Sequence[Dict[str, Any]], boxes: Sequence[Dict[str, float]]) -> List[List[Dict[str, Any]]]:
    """按笔画中心归页；落在页间空隙里的归给最近的一页。"""
    groups: List[List[Dict[str, Any]]] = [[] for _ in boxes]
    if not boxes:
        return groups
    for stroke in strokes:
        _, cy = _stroke_center(stroke)
        best, best_distance = 0, math.inf
        for index, box in enumerate(boxes):
            if box["y"] <= cy <= box["y"] + box["h"]:
                best = index
                break
            distance = min(abs(cy - box["y"]), abs(cy - (box["y"] + box["h"])))
            if distance < best_distance:
                best, best_distance = index, distance
        groups[best].append(stroke)
    return groups


def export_pdf(
    src: str | Path,
    strokes: Sequence[Dict[str, Any]],
    out: str | Path,
    doc: Optional[Dict[str, Any]] = None,
    blank_page: Optional[Callable[[int, List[Dict[str, Any]]], bytes]] = None,
    wanted: Optional[Sequence[int]] = None,
) -> Path:
    """把笔迹追加到原 PDF 的页上。原有的内容流不重写；画到最后没有还原坐标系的，整个包起来（:func:`_isolated`）。

    不给 ``doc`` 时白板上的页就是原件的每一页。给了 ``doc``（文档板的页面信息）时按白板上的
    页来：每一页取原件的哪一页看 ``doc`` 的页码映射，用户加的空白页由 ``blank_page(序号, 这一页的笔迹)``
    生成（一页的 PDF 字节，墨迹已经画好）。

    写完核对写了字的页和屏幕上是不是一样（:func:`_check_pages`）。只要其中几页时给 ``wanted``
    （白板上的页，从 0 起），别的页写坏了不碍事。
    """
    _pypdf()
    from pypdf.generic import (  # noqa: WPS433
        ArrayObject,
        DictionaryObject,
        NameObject,
        RectangleObject,
        StreamObject,
    )

    src = Path(src)
    if doc is None:
        info = probe(src)
        boxes = layout(info["pages"])
        sources: List[Optional[int]] = list(range(len(boxes)))
    else:
        from .models import doc_sources  # noqa: WPS433

        boxes = layout(doc["pages"])
        sources = doc_sources(doc)
    groups = group_by_page(strokes, boxes)

    try:
        writer, fields = _copied(src, sources, lambda index: blank_page and blank_page(index, groups[index]))
        _separate_pages(writer)
    except DocError:
        raise
    except Exception as exc:  # noqa: BLE001 - 文件坏了 pypdf 什么异常都抛：PdfReadError、TypeError、KeyError……
        # pdfium 会尽量修复，所以屏幕上看得到；pypdf 读不了就写不回 PDF
        log.warning("docs.export_pdf：%s 读不了，导不出 PDF", src.name, exc_info=True)
        raise DocError("原件的文件结构有损坏，屏幕上能显示，但写不回 PDF。可以导出 PNG") from exc

    def add_stream(raw: bytes):
        stream = StreamObject()
        stream._data = inkpdf.flate(raw)
        stream[NameObject("/Filter")] = NameObject("/FlateDecode")
        return writer._add_object(stream)

    uses = Counter(id(stream) for page in writer.pages for stream in _content_streams(page))
    annot_uses = annots.count(writer.pages)
    redrawn: Optional[Dict[int, List[Any]]] = None

    def drawn(source: int) -> List[Any]:
        """原件一页的批注，表单域是按填的值现画的。用到才画，写了字的页一次画完。"""
        nonlocal redrawn
        if redrawn is None:
            wanted = {s for s, group in zip(sources, groups) if s is not None and group}
            redrawn = annots.drawn_by_pdfium(src, sorted(wanted))
        if source not in redrawn:
            raise ValueError("外观画不出来")
        return redrawn[source]

    inked = set()
    for index, page in enumerate(writer.pages):
        if index >= len(boxes):
            continue
        if sources[index] is None:  # 空白页的墨迹在 blank_page 里已经画好，只差图片
            pasted = picturepdf.objects_of(groups[index])
            if pasted:
                inkpdf.add_resources(writer, page["/Resources"].get_object(), inkpdf.Ink(b"", set(), [], pasted))
            continue
        box, repaired = inkpdf.page_box(page)
        if repaired:  # 照原样写出去，别的阅读器里这一页可能是空的；写成屏幕上看到的那一块
            page[NameObject("/MediaBox")] = RectangleObject(box)
            page[NameObject("/CropBox")] = RectangleObject(box)
        if not groups[index]:
            continue
        geometry = inkpdf.page_geometry(page)
        origin = (boxes[index]["x"], boxes[index]["y"])
        ink = inkpdf.page_ink(groups[index], origin=origin, matrix=geometry[0])
        if not ink.content:
            continue
        inked.add(index)

        resources = page.get(NameObject("/Resources"))
        resources = resources.get_object() if resources is not None else None
        if not isinstance(resources, DictionaryObject):  # 没有，或者写成了 null
            resources = DictionaryObject()
            page[NameObject("/Resources")] = resources

        covered, forms = annots.bake(
            writer,
            page,
            groups[index],
            origin,
            geometry,
            annot_uses,
            page.raw_get("/Resources"),
            fields,
            partial(drawn, sources[index]),
        )

        streams = _content_streams(page)
        parts, sound = _decoded(streams)
        # 数据坏了的也包起来：有的阅读器遇到坏的内容流，后面的一概不画，笔迹就没了；包起来以后只丢那一个表单
        ending = pagecontent.ending(b" ".join(parts)) if parts is not None and sound else None
        form = None
        if ending is None:
            shared = any(uses[id(stream)] > 1 for stream in streams)
            form = _isolated(streams, parts, box, page.raw_get("/Resources"), shared)
            if form is None:
                log.warning("docs.export_pdf：第 %d 页的内容流解不开，照收拾干净的写，笔迹的位置没法保证", index + 1)
        contents = ArrayObject()
        if form is not None:
            # 资源另起一份，加上这个表单：原来的不能动（别的页可能也用），也不能少
            # （自己没写资源的批注外观、Type 3 字体会到页面上找）
            resources = DictionaryObject(resources)
            for key in ("/XObject", "/ExtGState", "/Font"):  # 要往里加东西的
                known = resources.get(NameObject(key))
                known = known.get_object() if known is not None else None
                resources[NameObject(key)] = DictionaryObject(known if isinstance(known, DictionaryObject) else {})
            name = "/WBpage"
            while name in resources["/XObject"]:
                name += "_"
            resources["/XObject"][NameObject(name)] = getattr(form, "indirect_reference", None) or writer._add_object(
                form
            )
            page[NameObject("/Resources")] = resources
            contents.append(add_stream(f"q {name} Do Q\n".encode()))
        else:
            contents.append(add_stream(ending.before if ending else b"q\n"))
            existing = page.get(NameObject("/Contents"))
            resolved = existing.get_object() if existing is not None else None
            existing = resolved if isinstance(resolved, ArrayObject) else [existing]
            # 指不到东西的不带：有的阅读器（poppler）遇到它，整页都不画，笔迹也就没了
            contents.extend(
                item for item in existing if item is not None and isinstance(item.get_object(), StreamObject)
            )
            contents.append(add_stream(ending.after if ending else b"Q\n"))
        if forms:
            objects = resources.get("/XObject")
            objects = objects.get_object() if objects is not None else None
            if not isinstance(objects, DictionaryObject):
                objects = DictionaryObject()
                resources[NameObject("/XObject")] = objects
            for name, form in forms.items():
                objects[NameObject(name)] = form
            contents.append(add_stream(covered))
        contents.append(add_stream(ink.content))
        page[NameObject("/Contents")] = contents
        inkpdf.add_resources(writer, resources, ink)

    out = Path(out)
    with open(out, "wb") as handle:
        writer.write(handle)
    _check_pages(src, out, sources, range(len(sources)) if wanted is None else wanted, inked)
    return out


def _copied(src: Path, sources: Sequence[Optional[int]], blank_page: Callable[[int], Optional[bytes]]):
    """一份要往上写笔迹的 PDF（pypdf 的 writer）：白板上每一页取原件的哪一页看 ``sources``，None 是空白页。

    一起返回的是原件里的表单域怎么画（``annots.form_fields``）；只取几页时 writer 里没有表单。
    """
    reader = pdfpages.open_reader(str(src))
    if reader.is_encrypted:
        # pdfium 打得开空密码的加密文件，pypdf 得自己先解一次
        try:
            if not reader.decrypt(""):
                raise DocError("这份 PDF 有密码，导不出来")
        except DocError:
            raise
        except Exception as exc:  # noqa: BLE001 - pypdf 的异常类型不稳定
            raise DocError("这份 PDF 有密码，导不出来") from exc
    pdfcopy.flatten(reader)
    fields = annots.form_fields(reader.trailer["/Root"])
    if sources == list(range(len(reader.pages))):
        return pdfcopy.whole(reader), fields  # 一页对一页：整份克隆，书签、元数据都留着

    def blank(index: int) -> bytes:
        page = blank_page(index)
        if not page:
            raise DocError("缺少空白页的生成方法")
        return page

    for source in sources:
        if source is not None and source >= len(reader.pages):
            raise DocError(f"原件没有第 {source + 1} 页")
    writer = pdfpages.copy_pages(reader, sources, blank)
    return writer, fields


def _separate_pages(writer) -> None:
    """同一个页对象在原件里当了好几页用（重复的页、空白页会这样省地方）：给后面的各发一个新编号。

    不分开的话这几页写出去是同一个对象，只剩最后一页的笔迹，还出现在每一页上。内容和资源照旧共用。
    """
    from pypdf.generic import NameObject  # noqa: WPS433

    kids = writer.root_object["/Pages"]["/Kids"]
    first: Dict[int, Any] = {}
    for index, page in enumerate(writer.pages):
        number = page.indirect_reference.idnum
        if first.setdefault(number, page) is page:
            continue
        page.indirect_reference = None  # 不清掉的话 _add_object 会把原来那个编号还回来
        page.pop(NameObject("/StructParents"), None)  # 这个编号只能给一页用
        kids[index] = writer._add_object(page)
        writer._replace_object(number, first[number])  # 那个编号下存的是最后一份，换回第一份


def _content_streams(page) -> List[Any]:
    """一页的内容流（pypdf 对象），按先后；指不到东西的跳过，和 pdfium 一样。"""
    from pypdf.generic import ArrayObject, StreamObject  # noqa: WPS433

    contents = page.get("/Contents")
    contents = contents.get_object() if contents is not None else None
    items = [item.get_object() for item in contents] if isinstance(contents, ArrayObject) else [contents]
    return [item for item in items if isinstance(item, StreamObject)]


def _decoded(streams: Sequence[Any]) -> Tuple[Optional[List[bytes]], bool]:
    """``(每一段内容流解开的内容, 是不是都没坏)``；有解不开的（太大、不认识的压缩）内容是 None。

    坏了的也尽量读出来，几段要接成一段时原件的内容才不会少。
    """
    parts, sound = [], True
    for number, stream in enumerate(streams, 1):
        try:
            layers = _filters(stream)
            if layers and layers[-1][0] == "/FlateDecode":
                packed = _unfiltered(stream._data, layers[:-1])
                data = _inflated(packed)
                if data is None:
                    # 压缩的数据坏了，pypdf 能救多少算多少，一点都救不出来时当成空的；pdfium 那时会照着原始字节读，
                    # 屏幕上看到的就是那样
                    log.info("docs._decoded：第 %d 段内容流的压缩数据坏了，或者太大", number)
                    sound = False
                    data = _unfiltered(packed, layers[-1:]) or stream._data
                elif layers[-1][1].get("/Predictor", 1) != 1:  # 解开以后还要还原，由 pypdf 来做
                    data = _unfiltered(packed, layers[-1:])
            else:
                data = _unfiltered(stream._data, layers)
        except Exception as exc:  # noqa: BLE001 - pypdf 的异常类型不稳定
            log.info("docs._decoded：第 %d 段内容流解不开：%s", number, exc)
            return None, False
        parts.append(data)
    return parts, sound


# 压缩方式的简写。规范只准内嵌图片用，pypdf 不认，pdfium 在哪里都认
_SHORT_FILTERS = {
    "/A85": "/ASCII85Decode",
    "/AHx": "/ASCIIHexDecode",
    "/Fl": "/FlateDecode",
    "/LZW": "/LZWDecode",
    "/RL": "/RunLengthDecode",
}


def _filters(stream) -> List[Tuple[str, Any]]:
    """内容流从外到里压缩了哪几层：``(压缩方式, 参数)``。

    同一件事有好几种写法：名字或者数组、直接写或者写成引用、全名或者简写、带不带参数。
    """
    from pypdf.generic import ArrayObject, DictionaryObject, NullObject  # noqa: WPS433

    def items(key) -> List[Any]:
        value = stream.get(key)
        value = value.get_object() if value is not None else None
        if value is None or isinstance(value, NullObject):
            return []
        return [item.get_object() for item in value] if isinstance(value, ArrayObject) else [value]

    names, settings = items("/Filter"), items("/DecodeParms")
    settings = [item if isinstance(item, DictionaryObject) else DictionaryObject() for item in settings]
    settings += [DictionaryObject()] * (len(names) - len(settings))
    return [(_SHORT_FILTERS.get(name, name), options) for name, options in zip(names, settings)]


def _unfiltered(data: bytes, layers: Sequence[Tuple[str, Any]]) -> bytes:
    """用 pypdf 去掉这几层压缩。"""
    from pypdf.generic import ArrayObject, EncodedStreamObject, NameObject  # noqa: WPS433

    if not layers:
        return data
    stream = EncodedStreamObject()
    stream._data = data
    stream[NameObject("/Filter")] = ArrayObject(NameObject(name) for name, _options in layers)
    stream[NameObject("/DecodeParms")] = ArrayObject(options for _name, options in layers)
    return stream.get_data()


def _inflated(packed: bytes) -> Optional[bytes]:
    """解开 Flate 压缩的数据；坏了的、太大的返回 None。"""
    engine = zlib.decompressobj()
    try:
        data = engine.decompress(packed, MAX_CONTENT)
    except zlib.error:  # 忽略：数据坏了，调用的 _decoded 会记日志
        return None
    if engine.unconsumed_tail or not (data or engine.eof):  # 太大，或者没有结尾又什么都没解出来
        return None
    return data


def _isolated(streams: Sequence[Any], parts: Optional[Sequence[bytes]], box, resources, shared: bool):
    """把一页原来的内容包成一个表单（Form XObject），它改过的坐标系、裁剪、画了一半的路径都留在里面。

    以前只在原内容前后各加一个 ``q``、``Q``：原内容少写了 ``Q``，笔迹就落在它的坐标系里；多写了 ``Q``，
    会把我们加的 ``q`` 弹掉，连原来的内容都会变样。包成表单以后，里面怎么写都影响不到外面。

    一个表单只能有一段内容，几段的要解开（``parts``）接成一段；有解不开的返回 None。
    """
    from pypdf.generic import (  # noqa: WPS433
        EncodedStreamObject,
        NameObject,
        RectangleObject,
        StreamObject,
    )

    if len(streams) == 1 and not shared:
        form = streams[0]  # 只有这一页用：就地加上表单的几项，内容一个字节不动
    elif len(streams) == 1:
        form = EncodedStreamObject()
        form.update(streams[0])
        form._data = streams[0]._data
    elif parts is None:
        return None
    else:
        form = StreamObject()
        form._data = inkpdf.flate(b" ".join(parts))
        form[NameObject("/Filter")] = NameObject("/FlateDecode")
    form[NameObject("/Type")] = NameObject("/XObject")
    form[NameObject("/Subtype")] = NameObject("/Form")
    # 往外放一点：正好压在页面边上时，边上那一排像素会被裁得发虚
    form[NameObject("/BBox")] = RectangleObject((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1))
    form[NameObject("/Resources")] = resources
    return form


def _check_pages(
    original: Path, written: Path, sources: Sequence[Optional[int]], wanted: Sequence[int], inked: Set[int]
) -> None:
    """导出的页必须和屏幕上的原件一样大、一样的朝向、露出同一块，不一样又写了字的抛 :class:`DocError`。

    屏幕上的页面由 pdfium 读原件，导出由 pypdf 读原件再写一遍。写坏的数字（``400.5.5``）、指向不存在的
    对象的页面框，两边读出来不一样，写出去的那一页就变了样，笔迹和内容会错位。这里拦住，不交出错的文件。
    没有写字的页照样导出，只记日志；没写字的页只比大小，比别的要把整页读进来。
    """
    # 用户加的空白页不来自原件，不用对
    pairs = [(sources[index], index, index in inked) for index in wanted if sources[index] is not None]
    if not pairs:
        return
    seen = docproc.call("compare", original, limit=docproc.EXPORT_LIMIT, written=str(written), pairs=pairs).value
    if len(seen["views"]) < len(pairs):
        raise DocError(f"白板有 {len(sources)} 页，导出的 PDF 只写出 {seen['count']} 页")
    for (source, _index, written_on), (shown, got) in zip(pairs, seen["views"]):
        if all(abs(a - b) <= 0.01 for a, b in zip(shown, got)):
            continue
        log.warning(
            "docs._check_pages：原件第 %d 页的页面框或者旋转写坏了，屏幕上是 %s，写进 PDF 后是 %s；%s",
            source + 1,
            shown,
            got,
            "上面写了字，不导出" if written_on else "上面没有写字，照样导出",
        )
        if written_on:
            raise DocError(f"原件第 {source + 1} 页的页面大小或方向写坏了，导出 PDF 后笔迹会错位。可以导出成图片")


def export_image(src: str | Path, strokes: Sequence[Dict[str, Any]], out: str | Path) -> Path:
    """把笔迹按原分辨率画到图片上；每笔只在自己的包围盒里栅格化。"""
    Image = _pil()

    with Image.open(src) as source:
        source.load()
        quantization = getattr(source, "quantization", None)
        subsampling = None
        if source.format == "JPEG":
            try:
                from PIL import JpegImagePlugin  # noqa: WPS433

                subsampling = JpegImagePlugin.get_sampling(source)
            except Exception as exc:  # noqa: BLE001  # pragma: no cover - 取不到就用默认
                log.info("docs.export_image：读不出 JPEG 的色度抽样，用默认值：%s", exc)
                subsampling = None
        profile = _profile_of(source)
        canvas = source.convert("RGBA")

    inkraster.paint_strokes(canvas, strokes)

    out = Path(out)
    suffix = out.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        options: Dict[str, Any] = {"optimize": True, **profile}
        if quantization:
            options["qtables"] = quantization
        else:
            options["quality"] = 90
        if subsampling is not None and subsampling >= 0:
            options["subsampling"] = subsampling
        canvas.convert("RGB").save(out, "JPEG", **options)
    else:
        canvas.save(out, "PNG", optimize=True, **profile)
    return out


def export(src: str | Path, strokes: Sequence[Dict[str, Any]], out: str | Path) -> Path:
    if kind_of(src) == "pdf":
        return export_pdf(src, strokes, out)
    return export_image(src, strokes, out)


def default_export_name(meta: Dict[str, Any]) -> str:
    doc = doc_of(meta) or {}
    stem = Path(doc.get("name") or "document").stem or "document"
    ext = doc.get("ext") or ".pdf"
    if ext in (".gif", ".bmp", ".webp", ".tif", ".tiff"):
        ext = ".png"
    return f"{stem}-批注{ext}"
