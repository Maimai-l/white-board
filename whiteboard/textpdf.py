"""把文字框写成 PDF 里真正的文字：能选中、能搜索，和屏幕上排得一样。

文字框的格式见 docs/format.md「文字框」。屏幕上怎么排（text.js）这里照着做一遍：

* 分行以笔画里存的 ``br``（自动换行的位置）和字里的换行符为准，不在这里重新量；
* 行高、留白、基线位置和 text.js 的常数一致（tests/test_textpdf.py 把两边对起来）；
* 字体和屏幕上用的一样：Mac 上是苹方，其他系统按 text.js 的 ``TEXT_FONT`` 顺序找，
  都没有就和浏览器一样用系统的无衬线字体，中文缺字再落到系统的中文字体上；
* 主字体里没有的字（苹方没有韩文，也没有 ⇒ ⊂ ✓ 这些符号）问系统用哪个字体补，和浏览器
  补的是同一个；
* 彩色表情（Mac）没有轮廓，由系统画成图片（emoji.py），放进一个 Type 3 字体：每个表情是这个字体里的一个字，
  所以一样能选中、搜索，复制出来是原来的字，几个字合成的也是。画不出来的导出成空白，日志里有一行。

每一页只嵌入这一页用到的字（fontTools 截子集），所以一页几十个字也就几十 KB。字体
是 TrueType 轮廓的写成 CIDFontType2，CFF 轮廓的写成 CIDFontType0（OpenType 封装），
都带 ToUnicode，复制出来是原来的字。没有粗体字形的字体用描边加粗，和浏览器的
仿粗体一样。
"""

from __future__ import annotations

import glob
import hashlib
import io
import logging
import os
import re
import subprocess
import sys
import threading
from bisect import bisect_right
from functools import lru_cache
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple, Union

from . import emoji

log = logging.getLogger(__name__)

TEXT_TOOL = "text"
# 下面几个必须和 packages/inksync/inksync/web/text.js 一致
LINE_HEIGHT = 1.4
PAD_X = 0.4
PAD_Y = 0.3
DEFAULT_FS = 18.0
TEXT_FAMILIES = ("PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC")
BOLD_WEIGHT = 600
# 仿粗体的描边宽度（字号的比例）。Chrome（Skia）在 9px 时加粗 1/24、36px 时 1/32；
# 文字框常用的字号在这中间，取中间值
FAKE_BOLD = 1 / 28


# ------------------------------------------------------------------ 排版（和 text.js 一样）


def is_text(stroke: Dict[str, Any]) -> bool:
    return isinstance(stroke, dict) and stroke.get("tool") == TEXT_TOOL


def font_size(stroke: Dict[str, Any]) -> float:
    try:
        size = float(stroke.get("fs") or DEFAULT_FS)
    except (TypeError, ValueError):  # 忽略：读进来时已经校验过，这里给不合格式的兜底一个默认字号
        size = DEFAULT_FS
    return size if size > 0 else DEFAULT_FS


def row_height(stroke: Dict[str, Any]) -> float:
    """一行占多高：框自己的行距；没有，或者比字号还小，就按字号（和 text.js 的 rowHeight 一样）。"""
    spacing, size = float(stroke.get("lh") or 0), font_size(stroke)
    return spacing if spacing >= size else size * LINE_HEIGHT


def frame(stroke: Dict[str, Any]) -> Tuple[float, float, float, float]:
    p = stroke.get("p") or [0, 0, 0, 0, 0, 0]
    return float(p[0]), float(p[1]), float(p[3]), float(p[4])


# 接在前一个字后面、和它合成一个表情的字，和 text.js 的 JOINS_BEFORE、AFTER_JOINER、FLAG_LETTER 一样
_JOINS_BEFORE = re.compile("[\u200d\ufe00-\ufe0f\u20e3\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f]")
_AFTER_JOINER = re.compile("[\u2190-\u2bff\U0001f000-\U0001faff]")
_FLAG_LETTER = re.compile("[\U0001f1e6-\U0001f1ff]")
# 一个表情最多由几个字合成：现有的最多 10 个，国旗一类用标记字母的留够余地。更长的一段段画
_LONGEST_EMOJI = 32
_MAY_JOIN = re.compile("[\u200d\u20e3\ufe00-\ufe0f\U00010000-\U0010ffff]")


@lru_cache(maxsize=16)
def _emoji_starts(text: str) -> Sequence[int]:
    """每个字属于从哪个下标开始的表情；不和前面合成一个的就是它自己。末尾多一个 ``len(text)``。

    从头走一遍算出来，和 text.js 的 emojiStarts 一样。"""
    if not _MAY_JOIN.search(text):
        return range(len(text) + 1)
    out: List[int] = []
    start = flags = 0  # flags：前面挨着几个国旗字母
    before = ""
    for i, ch in enumerate(text):
        flag = bool(_FLAG_LETTER.match(ch))
        joined = _JOINS_BEFORE.match(ch) or (_AFTER_JOINER.match(ch) if before == "\u200d" else flag and flags % 2 == 1)
        if not joined or before == "\n":
            start = i
        out.append(start)
        flags = flags + 1 if flag else 0
        before = ch
    return out + [len(text)]


@lru_cache(maxsize=16)
def _indexes(text: str) -> Sequence[int]:
    """存着的位置（UTF-16，docs/format.md「文字框」）换成 ``text`` 的下标的表。

    落在一个表情中间的位置，算成在这个表情前面。"""
    starts = _emoji_starts(text)
    if text.isascii() or max(text) <= "\uffff":
        return starts
    out: List[int] = []
    for ch, start in zip(text, starts):
        out += [start, start] if ch > "\uffff" else [start]
    return out + [len(text)]


def _whole(text: str, offsets: Iterable[int]) -> List[int]:
    """把一串存着的位置换成 ``text`` 的下标。"""
    indexes = _indexes(text)
    return [indexes[max(0, min(offset, len(indexes) - 1))] for offset in offsets]


def _breaks(stroke: Dict[str, Any]) -> List[int]:
    """自动换行的位置，换成 ``x`` 的下标。"""
    if stroke.get("aw"):
        return []  # 自动宽度的字只在换行符处换行
    text = stroke.get("x") or ""
    br = stroke.get("br")
    if not isinstance(br, list):
        return []
    length = len(_indexes(text)) - 1
    last = 0
    for b in br:
        if not isinstance(b, int) or b <= last or b >= length:
            return []  # 和 text.js 的 validBreaks 一样：不合格就当没有
        last = b
    return _whole(text, br)


def lines(stroke: Dict[str, Any]) -> List[Tuple[int, int]]:
    """分行：``[(start, end)]``，是 ``x`` 的下标，end 不含行尾的换行符。空字也有一行。"""
    text = stroke.get("x") or ""
    cuts = set(_breaks(stroke))
    out: List[Tuple[int, int]] = []
    start = 0
    for i in range(len(text) + 1):
        if i == len(text):
            out.append((start, i))
            break
        if text[i] == "\n":
            out.append((start, i))
            start = i + 1
            continue
        if i in cuts and i > start:
            out.append((start, i))
            start = i
    return out


def bold_ranges(stroke: Dict[str, Any]) -> List[int]:
    """粗体的区间 ``[起, 止, ...]``，换成 ``x`` 的下标。"""
    return _whole(stroke.get("x") or "", stroke.get("b") or [])


def runs(
    stroke: Dict[str, Any], start: int, end: int, ranges: Optional[Sequence[int]] = None
) -> List[Tuple[int, int, bool]]:
    """把 [start, end) 按粗细切段：``[(start, end, bold)]``，都是 ``x`` 的下标。

    一行一行切同一个框时，``ranges``（``bold_ranges``）只算一次传进来。"""
    if ranges is None:
        ranges = bold_ranges(stroke)
    out: List[Tuple[int, int, bool]] = []
    at = start

    def add(to: int, bold: bool) -> None:
        nonlocal at
        if to <= at:
            return
        if out and out[-1][2] == bold:
            out[-1] = (out[-1][0], to, bold)
        else:
            out.append((at, to, bold))
        at = to

    # 从第一个止在 start 之后的区间开始：位置递增，start 之后的第一个位置要么是它的起，要么是它的止
    for k in range(bisect_right(ranges, start) // 2 * 2, len(ranges) - 1, 2):
        if ranges[k] >= end:
            break
        add(ranges[k], False)
        add(min(ranges[k + 1], end), True)
    add(end, False)
    return out


def bottom(stroke: Dict[str, Any]) -> float:
    """框的下边：至少和拖出来的一样高，字多了往下长（和 text.js 的 textLayout 一样）。"""
    x0, y0, _, y1 = frame(stroke)
    fs = font_size(stroke)
    return max(y1, y0 + len(lines(stroke)) * row_height(stroke) + 2 * fs * PAD_Y)


def bbox(stroke: Dict[str, Any]) -> Tuple[float, float, float, float]:
    x0, y0, x1, _ = frame(stroke)
    return x0, y0, x1, bottom(stroke)


# ------------------------------------------------------------------ 字体


class Face:
    """一个字体文件里的一个字形（TTC 里按序号取）。fontTools 对象用到时才读。"""

    def __init__(self, path: str, index: int = 0):
        self.path = path
        self.index = index
        self._font = None
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f"Face({os.path.basename(self.path)}#{self.index})"

    @property
    def font(self):
        with self._lock:
            if self._font is None:
                from fontTools.ttLib import TTFont  # noqa: WPS433 - 导出时才用到

                self._font = TTFont(self.path, fontNumber=self.index, lazy=True)
            return self._font

    @property
    def cmap(self) -> Dict[int, str]:
        return self.font.getBestCmap() or {}

    @property
    def upem(self) -> int:
        return int(self.font["head"].unitsPerEm)

    @property
    def is_cff(self) -> bool:
        return "CFF " in self.font

    def advance(self, glyph: str) -> int:
        return int(self.font["hmtx"][glyph][0])

    def metrics(self) -> Tuple[float, float]:
        """上伸、下伸（正数，单位 em）。规则和浏览器取行内基线的一样：字体要求用 typo 值时
        用 typo，否则用 hhea，都是 0 时退到 OS/2 的 win 值。"""
        font = self.font
        upem = float(self.upem)
        os2 = font["OS/2"] if "OS/2" in font else None
        if os2 is not None and os2.fsSelection & (1 << 7):
            return os2.sTypoAscender / upem, -os2.sTypoDescender / upem
        hhea = font["hhea"]
        if hhea.ascent or hhea.descent:
            return hhea.ascent / upem, -hhea.descent / upem
        if os2 is not None:
            return os2.usWinAscent / upem, os2.usWinDescent / upem
        return 0.8, 0.2

    def embeddable(self) -> bool:
        font = self.font
        if "OS/2" not in font:
            return True
        fs_type = font["OS/2"].fsType
        # 只有「受限」（bit 1）且没有放开别的权限时不能嵌入
        return not (fs_type & 0x0002 and not fs_type & 0x000C)

    def family(self) -> str:
        name = self.font["name"]
        return str(name.getDebugName(16) or name.getDebugName(1) or "")

    def style(self) -> str:
        name = self.font["name"]
        return str(name.getDebugName(17) or name.getDebugName(2) or "")

    def postscript_name(self) -> str:
        return str(self.font["name"].getDebugName(6) or "")

    def is_bold(self) -> bool:
        return "OS/2" in self.font and self.font["OS/2"].usWeightClass >= 600

    def has_outlines(self) -> bool:
        """有没有能嵌进 PDF 的轮廓：彩色表情的字体里是图片，没有。"""
        return self.is_cff or ("glyf" in self.font and "sbix" not in self.font)


Outline = List[Tuple[str, Tuple[Tuple[float, float], ...]]]


def _mac_outline(name: str, glyph_id: int) -> Tuple[float, Outline]:
    """系统字体里一个字形的宽度和轮廓，单位是 1/1000 em：``[(moveTo / lineTo / curveTo / closePath, 点)]``。"""
    import AppKit

    font = AppKit.NSFont.fontWithName_size_(name, 1000)
    path = AppKit.NSBezierPath.bezierPath()
    path.moveToPoint_((0, 0))  # 没有当前点时 AppKit 不肯往里加字形
    path.appendBezierPathWithCGGlyph_inFont_(glyph_id, font)
    names = {0: "moveTo", 1: "lineTo", 2: "curveTo", 3: "closePath"}
    out: Outline = []
    for k in range(path.elementCount()):
        kind, points = path.elementAtIndex_associatedPoints_(k, None)
        points = () if kind == 3 else tuple((point.x, point.y) for point in points)
        if kind == 0 and out and out[-1][0] == "moveTo":
            out.pop()  # 上面垫的那个点、连着的两个起点：只留后一个
        out.append((names[kind], points))
    if out and out[-1][0] == "moveTo":
        out.pop()
    return font.advancementForCGGlyph_(glyph_id).width, out


class SystemFace(Face):
    """轮廓只有系统画得出来的字体：macOS 15 起的苹方（PingFangUI.ttc）用苹果自己的可变字体格式（``hvgl``），
    fontTools 读得了字符表，读不了轮廓。字形的宽度和轮廓问系统要，用到的字现造一个字体嵌进 PDF。"""

    def __init__(self, path: str, index: int, name: str):
        super().__init__(path, index)
        self.name = name

    def __repr__(self) -> str:
        return f"SystemFace({self.name})"

    @property
    def is_cff(self) -> bool:
        return True

    def advance(self, glyph: str) -> int:
        return round(_system_outline(self.name, self.font.getGlyphID(glyph))[0] * self.upem / 1000)

    def postscript_name(self) -> str:
        return self.name

    def is_bold(self) -> bool:
        return "Semibold" in self.name

    def has_outlines(self) -> bool:
        return True

    def subset(self, chars: str) -> bytes:
        """只含这些字的字体（CFF）。"""
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.t2CharStringPen import T2CharStringPen

        cmap = self.cmap
        used = {code: cmap[code] for code in sorted({ord(ch) for ch in chars}) if code in cmap}
        order = [".notdef"] + sorted(set(used.values()) - {".notdef"})
        names = {glyph: f"g{index}" if index else ".notdef" for index, glyph in enumerate(order)}
        strings, widths = {}, {}
        for glyph in order:
            width, outline = _system_outline(self.name, self.font.getGlyphID(glyph))
            pen = T2CharStringPen(round(width), None)
            for index, (kind, points) in enumerate(outline):
                getattr(pen, kind)(*points)
                if kind != "closePath" and (index + 1 == len(outline) or outline[index + 1][0] == "moveTo"):
                    pen.closePath()  # 字形都是封闭的，没写明的这里补上
            strings[names[glyph]] = pen.getCharString()
            widths[names[glyph]] = (round(width), 0)
        ascent, descent = (round(value * 1000) for value in self.metrics())
        builder = FontBuilder(1000, isTTF=False)
        builder.setupGlyphOrder([names[glyph] for glyph in order])
        builder.setupCharacterMap({code: names[glyph] for code, glyph in used.items()})
        builder.setupCFF(self.name, {"FullName": self.name}, strings, {})
        builder.setupHorizontalMetrics(widths)
        builder.setupHorizontalHeader(ascent=ascent, descent=-descent)
        builder.setupNameTable({"familyName": self.name, "styleName": "Regular", "psName": self.name})
        builder.setupOS2(sCapHeight=round(getattr(self.font["OS/2"], "sCapHeight", 0) * 1000 / self.upem))
        builder.setupPost()
        buffer = io.BytesIO()
        builder.save(buffer)
        return buffer.getvalue()


@lru_cache(maxsize=4096)
def _system_outline(name: str, glyph_id: int) -> Tuple[float, Outline]:
    return _mac_outline(name, glyph_id)


class FacePair(NamedTuple):
    regular: Face
    bold: Optional[Face]  # None：没有粗体字形，用描边加粗


def _ttc_faces(path: str) -> List[Face]:
    from fontTools.ttLib import TTCollection  # noqa: WPS433

    if not path.lower().endswith((".ttc", ".otc")):
        return [Face(path, 0)]
    with open(path, "rb") as handle:
        count = len(TTCollection(handle, lazy=True).fonts)
    return [Face(path, i) for i in range(count)]


def _pick(faces: Sequence[Face], family: str, styles: Sequence[str]) -> Optional[Face]:
    for style in styles:
        for face in faces:
            if face.family() == family and face.style().lower() == style.lower():
                return face
    return None


def _system_face(name: str, family: str) -> Optional[SystemFace]:
    """按名字问系统要一个字体。没有这个字体，或者它的文件里没有 ``family`` 的字符表时是 None。"""
    import AppKit

    font = AppKit.NSFont.fontWithName_size_(name, 16)
    if font is None or str(font.fontName()) != name:
        return None
    url = _core_text()["CTFontCopyAttribute"](font, "NSCTFontFileURLAttribute")
    if url is None:
        return None
    path = str(url.path())
    # 一个文件里有简体、繁体、香港几套，同一个字用的字形不同，要拿对那一套的字符表
    for face in _ttc_faces(path):
        if face.family().lstrip(".") == family or face.postscript_name().lstrip(".").startswith(
            family.replace(" ", "")
        ):
            return SystemFace(path, face.index, name)
    log.warning("textpdf._system_face：%s 里没有 %s", path, family)
    return None


def _system_pingfang() -> List[FacePair]:
    """macOS 15 起的苹方：文件换了地方和格式，只能通过系统用。"""
    try:
        regular = _system_face("PingFangSC-Regular", "PingFang SC")
        return [FacePair(regular, _system_face("PingFangSC-Semibold", "PingFang SC"))] if regular else []
    except Exception as exc:  # noqa: BLE001 - 问不到就用下面的字体，不能让整份导出失败
        log.warning("textpdf._system_pingfang：问系统要苹方失败：%s", exc)
        return []


def _mac_chain() -> List[FacePair]:
    """Mac：苹方（系统字体新的版本放在 AssetsV2 里，macOS 15 起要问系统），没有就用冬青黑体、华文黑体。"""
    candidates = [
        ("PingFang SC", ["/System/Library/Fonts/PingFang.ttc"]),
        (
            "PingFang SC",
            sorted(glob.glob("/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*.asset/AssetData/PingFang.ttc")),
        ),
        ("Hiragino Sans GB", ["/System/Library/Fonts/Hiragino Sans GB.ttc"]),
        ("Heiti SC", ["/System/Library/Fonts/STHeiti Medium.ttc", "/System/Library/Fonts/STHeiti Light.ttc"]),
    ]
    for family, paths in candidates:
        if family != "PingFang SC":
            chain = _system_pingfang()
            if chain:
                return chain
        for path in paths:
            if not os.path.exists(path):
                continue
            try:
                faces = _ttc_faces(path)
                regular = _pick(faces, family, ["Regular", "W3", "Light"]) or faces[0]
                bold = _pick(faces, family, ["Semibold", "W6", "Medium", "Bold"])
                return [FacePair(regular, bold)]
            except Exception as exc:  # noqa: BLE001 - 字体文件读不了就换下一个
                log.warning("textpdf._mac_chain：读不了字体 %s：%s", path, exc)
    return []


def _fc_match(pattern: str) -> Optional[Face]:
    try:
        out = subprocess.run(
            ["fc-match", "-f", "%{file}|%{index}", pattern], capture_output=True, text=True, timeout=10, check=False
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("textpdf._fc_match：fc-match %s 失败：%s", pattern, exc)
        return None
    if "|" not in out:
        return None
    path, _, index = out.partition("|")
    return Face(path, int(index or 0)) if os.path.exists(path) else None


def _fc_has(family: str) -> bool:
    try:
        out = subprocess.run(["fc-list", family, "family"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("textpdf._fc_has：fc-list %s 失败：%s", family, exc)
        return False
    return bool(out.stdout.strip())


def _fc_pair(pattern: str) -> Optional[FacePair]:
    regular = _fc_match(pattern)
    if regular is None:
        return None
    bold = _fc_match(pattern + ":weight=demibold")
    if bold is not None and (bold.path, bold.index) == (regular.path, regular.index):
        bold = None
    return FacePair(regular, bold)


def _fontconfig_chain() -> List[FacePair]:
    """其他系统（从源码在 Linux 上跑、测试）：和浏览器一样，按 TEXT_FONT 的顺序找第一个装了的；
    都没有时 TEXT_FONT 落到 sans-serif，Chrome 在 Linux 上把它当成 Arial（fontconfig 再换成
    Liberation Sans 之类），中文缺字时落到系统给中文配的字体。"""
    for family in TEXT_FAMILIES:
        if _fc_has(family):
            pair = _fc_pair(family)
            if pair is not None:
                return [pair]
    chain = [pair for pair in (_fc_pair("Arial"), _fc_pair("sans-serif:lang=zh-cn")) if pair is not None]
    unique: List[FacePair] = []
    for pair in chain:
        if all((pair.regular.path, pair.regular.index) != (p.regular.path, p.regular.index) for p in unique):
            unique.append(pair)
    return unique


@lru_cache(maxsize=1)
def font_chain() -> Tuple[FacePair, ...]:
    """文字框用的字体，按缺字时往后找的顺序排。找不到任何字体时为空，文字不导出。"""
    chain = _mac_chain() if sys.platform == "darwin" else []
    if not chain:
        chain = _fontconfig_chain()
    log.info("textpdf.font_chain：%s", [(p.regular, p.bold) for p in chain])
    return tuple(chain)


@lru_cache(maxsize=1)
def _core_text() -> Dict[str, Any]:
    """CoreText 的两个函数。requirements 里没有 pyobjc 的 CoreText 包，直接从系统框架里取。"""
    import objc
    from Foundation import NSBundle

    bundle = NSBundle.bundleWithPath_("/System/Library/Frameworks/CoreText.framework")
    functions: Dict[str, Any] = {}
    objc.loadBundleFunctions(
        bundle,
        functions,
        [("CTFontCreateForString", b"@@@{_NSRange=QQ}"), ("CTFontCopyAttribute", b"@@@")],
    )
    return functions


def _mac_font_for(text: str, bold: bool, size: float = 16):
    """系统用哪个字体画苹方里没有的字（NSFont）：和 WebKit 问的是同一个接口，所以和屏幕上是同一个字体。"""
    import AppKit

    base = AppKit.NSFont.fontWithName_size_("PingFangSC-Semibold" if bold else "PingFangSC-Regular", size)
    if base is None:
        base = AppKit.NSFont.systemFontOfSize_(size)
    return _core_text()["CTFontCreateForString"](base, text, (0, len(text.encode("utf-16-le")) // 2))


def _mac_substitute(ch: str, bold: bool) -> Optional[Face]:
    found = _mac_font_for(ch, bold)
    url = _core_text()["CTFontCopyAttribute"](found, "NSCTFontFileURLAttribute")
    if url is None:
        return None
    wanted = str(found.fontName())
    if wanted == "LastResort":  # 哪个字体都没有这个字：系统给的是画方框的占位字体
        return None
    faces = _ttc_faces(str(url.path()))
    exact = next((face for face in faces if face.postscript_name() == wanted), None)
    # 可变字体的文件里只有一种粗细的名字，按横线前面的字体名找
    same = next((face for face in faces if face.postscript_name().split("-")[0] == wanted.split("-")[0]), None)
    face = exact or same or faces[0]
    return SystemFace(face.path, face.index, wanted) if "hvgl" in face.font else face


@lru_cache(maxsize=2048)
def _substitute(ch: str, bold: bool) -> Optional[Face]:
    """主字体里没有的字用哪个字体；找不到、或者那个字体没有轮廓（彩色表情）时是 None。"""
    try:
        if sys.platform == "darwin":
            face = _mac_substitute(ch, bold)
        else:
            weight = ":weight=demibold" if bold else ""
            face = _fc_match(f"sans-serif:charset={ord(ch):x}{weight}")
        if face is None or ord(ch) not in face.cmap or not face.has_outlines():
            return None
        if isinstance(face, SystemFace):
            return _shared_system_face(face.path, face.index, face.name)
        return _shared_face(face.path, face.index)
    except Exception as exc:  # noqa: BLE001 - 找不到补字的字体不能让整份导出失败
        log.warning("textpdf._substitute：给 U+%04X 找字体失败：%s", ord(ch), exc)
        return None


@lru_cache(maxsize=64)
def _shared_face(path: str, index: int) -> Face:
    """同一个字体只留一份：一页里用到它的字才会截进同一个子集。"""
    return Face(path, index)


@lru_cache(maxsize=64)
def _shared_system_face(path: str, index: int, name: str) -> Face:
    return SystemFace(path, index, name)


def baseline_ratio(chain: Sequence[FacePair]) -> float:
    """行高是 LINE_HEIGHT 时，基线在一行里的位置（相对行顶，按字号的比例），和 text.js 的 baselineRatio 一样算。"""
    if not chain:
        return 0.5 * LINE_HEIGHT + 0.35
    ascent, descent = chain[0].regular.metrics()
    return (LINE_HEIGHT - (ascent + descent)) / 2 + ascent


# ------------------------------------------------------------------ 嵌入


class Embedded(NamedTuple):
    """一页里一个字体的子集，加上写 PDF 字体对象要用的数。"""

    name: str  # 资源名：前缀加子集的标签，例如 /WBtABCDEF；同一份子集同一个名字，几页共用 /Resources 时不会互相覆盖
    base_font: str  # 子集名，例如 ABCDEF+PingFangSC-Regular
    program: bytes  # 字体文件（子集）
    cff: bool
    widths: Dict[int, int]  # CID → 宽度（1/1000 em）
    to_unicode: Dict[int, str]  # CID → 字
    bbox: Tuple[int, int, int, int]
    ascent: int
    descent: int
    cap_height: int


class EmojiFont(NamedTuple):
    """一页里的彩色表情，写成一个 Type 3 字体：第 n 个字（从 1 起）是第 n 个表情。"""

    name: str
    glyphs: List[Tuple[str, emoji.Picture]]


class _Emoji(NamedTuple):
    text: str  # 一个表情，可以由几个字合成
    picture: emoji.Picture
    x: float
    y: float
    fs: float

    @property
    def key(self) -> Tuple[str, float]:
        """同一个表情在大字号下是同一张图片，只嵌一份。"""
        return self.text, emoji.drawn_at(self.fs)


class _Piece(NamedTuple):
    face: Face
    fake_bold: bool
    text: str
    x: float
    y: float
    fs: float
    color: str


def _face_for(chain: Sequence[FacePair], ch: str, bold: bool) -> Tuple[Face, bool]:
    code = ord(ch)
    for pair in chain:
        if code in pair.regular.cmap:
            if bold:
                if pair.bold is not None and code in pair.bold.cmap:
                    return pair.bold, False
                return pair.regular, True
            return pair.regular, False
    face = _substitute(ch, bold)
    if face is not None:
        return face, bold and not face.is_bold()
    pair = chain[0]
    if bold and pair.bold is not None:
        return pair.bold, False
    return pair.regular, bold


def _advance(face: Face, ch: str) -> float:
    glyph = face.cmap.get(ord(ch), ".notdef")
    try:
        return face.advance(glyph) / face.upem
    except KeyError:  # 忽略：字形表里没有这个名字时按半个字宽算，只影响后面字的位置
        return 0.5


def _picture_for(chain: Sequence[FacePair], text: str, bold: bool, fs: float) -> Optional[emoji.Picture]:
    """``text``（一个字，或者合成一个表情的几个字）是彩色表情时，它的图片。"""
    if len(text) == 1 and (any(ord(text) in pair.regular.cmap for pair in chain) or _substitute(text, bold)):
        return None
    return emoji.picture(text, fs)


def layout(strokes: Iterable[Dict[str, Any]], chain: Sequence[FacePair]) -> List[Union[_Piece, _Emoji]]:
    """把文字框排成一段段同字体、同粗细的字（世界坐标，y 是基线），彩色表情一个一段。"""
    pieces: List[Union[_Piece, _Emoji]] = []
    # 这次问过的图片，画不出来的也记着：同一个表情只画一次、只留一份，画不出来的只记一行日志
    pictures: Dict[Tuple[str, bool, float], Optional[emoji.Picture]] = {}
    base = baseline_ratio(chain)
    for stroke in strokes:
        text = stroke.get("x") or ""
        if not text.strip():
            continue
        fs = font_size(stroke)
        x0, y0, _, _ = frame(stroke)
        height = row_height(stroke)
        # 行高多出来的部分上下平分，和 text.js 的 baselineAt 一样
        first = y0 + fs * PAD_Y + (height - fs * LINE_HEIGHT) / 2 + base * fs
        color = stroke.get("color") or "#1b1b1f"
        ranges = bold_ranges(stroke)
        starts = _emoji_starts(text)
        for row, (start, end) in enumerate(lines(stroke)):
            x = x0 + fs * PAD_X
            y = first + row * height
            for run_start, run_end, bold in runs(stroke, start, end, ranges):
                current: Optional[Tuple[Face, bool]] = None
                chunk = ""
                chunk_x = x
                done = run_start  # 前面的都排好了
                cut = run_start  # 太长的一组从这里接着画
                for i in range(run_start, run_end):
                    if i < done:
                        continue
                    if starts[i] == i or i == cut:
                        done = i + 1
                        while done < min(run_end, i + _LONGEST_EMOJI) and starts[done] == starts[i]:
                            done += 1
                        cut = done
                        key = (text[i:done], bold, emoji.drawn_at(fs))
                        if key not in pictures:
                            pictures[key] = _picture_for(chain, text[i:done], bold, fs)
                        picture = pictures[key]
                        if picture is not None:
                            if chunk and current is not None:
                                pieces.append(_Piece(current[0], current[1], chunk, chunk_x, y, fs, color))
                            pieces.append(_Emoji(text[i:done], picture, x, y, fs))
                            x += picture.advance * fs
                            current, chunk, chunk_x = None, "", x
                            continue
                        done = i + 1  # 不是彩色表情：一个字一个字来
                    ch = text[i]
                    face, fake = _face_for(chain, ch, bold)
                    if current is not None and (face, fake) != current:
                        pieces.append(_Piece(current[0], current[1], chunk, chunk_x, y, fs, color))
                        chunk, chunk_x = "", x
                    current = (face, fake)
                    chunk += ch
                    if ord(ch) not in face.cmap and starts[i] != i:
                        # 几个字合成的表情没有轮廓时整个只占一个字宽：后面的字另起一段，不被推远
                        pieces.append(_Piece(face, fake, chunk, chunk_x, y, fs, color))
                        current, chunk, chunk_x = None, "", x
                        continue
                    x += _advance(face, ch) * fs
                if chunk and current is not None:
                    pieces.append(_Piece(current[0], current[1], chunk, chunk_x, y, fs, color))
    return pieces


def _subset(face: Face, chars: str) -> Tuple[bytes, Any]:
    """截出只含这些字的子集，返回 ``(字体文件, 子集的 TTFont)``。"""
    from fontTools import subset  # noqa: WPS433
    from fontTools.ttLib import TTFont  # noqa: WPS433

    options = subset.Options()
    options.retain_gids = False
    options.notdef_outline = True
    options.hinting = False
    options.desubroutinize = True
    options.name_IDs = ["*"]
    options.layout_features = []
    options.drop_tables += [
        "EBDT",
        "EBLC",
        "EBSC",
        "BDF ",
        "FFTM",
        "sbix",
        "CBDT",
        "CBLC",
        "SVG ",
        "COLR",
        "CPAL",
        "DSIG",
    ]
    if isinstance(face, SystemFace):
        data = face.subset(chars)
        return data, TTFont(io.BytesIO(data))
    font = TTFont(face.path, fontNumber=face.index)
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=sorted({ord(c) for c in chars}))
    subsetter.subset(font)
    _renumber_cids(font)
    buffer = io.BytesIO()
    font.save(buffer)
    data = buffer.getvalue()
    return data, TTFont(io.BytesIO(data))


def _renumber_cids(font) -> None:
    """按 CID 编号的 CFF（苹方）截子集后，CID 还是原字体里的（「A」是 36），字形却只剩几个。
    规范上阅读器该按 charset 把 CID 换成字形，但 pdfium（Chrome、导出 PNG）直接拿 CID 当字形序号，
    画出别的字或者什么都不画。这里把子集重新编号，让第 n 个字形的 CID 就是 n，哪种阅读器都对得上。
    排版用的表（GPOS、GSUB 这些）PDF 里用不到，顺手去掉，免得还要跟着改名。"""
    if "CFF " not in font:
        return
    top = font["CFF "].cff.topDictIndex[0]
    if not hasattr(top, "ROS"):
        return
    order = font.getGlyphOrder()
    names = [".notdef"] + [f"cid{index:05d}" for index in range(1, len(order))]
    if names == order:
        return
    rename = dict(zip(order, names))
    for tag in ("GPOS", "GSUB", "GDEF", "BASE", "JSTF", "MATH", "VORG", "vhea", "vmtx"):
        if tag in font:
            del font[tag]
    strings = top.CharStrings
    strings.charStrings = {rename[name]: value for name, value in strings.charStrings.items()}
    top.charset = names
    top.CIDCount = len(names)
    font["hmtx"].metrics = {rename[name]: value for name, value in font["hmtx"].metrics.items()}
    for table in font["cmap"].tables:
        table.cmap = {code: rename[name] for code, name in table.cmap.items()}
    font.setGlyphOrder(names)


def _cid_of(font, glyph: str) -> int:
    gid = font.getGlyphID(glyph)
    if "CFF " not in font:
        return gid
    top = font["CFF "].cff.topDictIndex[0]
    if not hasattr(top, "ROS"):
        return gid  # 不是按 CID 编的 CFF：CID 就是字形序号
    # 按 CID 编的 CFF：字形名是 cid01234 这样，CID 是后面的数
    name = top.charset[gid]
    return int(name[3:]) if name.startswith("cid") else gid


def _embed(prefix: str, face: Face, chars: str) -> Tuple[Embedded, Dict[str, int]]:
    program, sub = _subset(face, chars)
    cmap = sub.getBestCmap() or {}
    upem = float(sub["head"].unitsPerEm)
    scale = 1000.0 / upem
    cids: Dict[str, int] = {}
    widths: Dict[int, int] = {}
    to_unicode: Dict[int, str] = {}
    hmtx = sub["hmtx"]
    for ch in sorted(set(chars)):
        glyph = cmap.get(ord(ch), ".notdef")
        cid = _cid_of(sub, glyph)
        cids[ch] = cid
        widths[cid] = round(hmtx[glyph][0] * scale)
        if glyph != ".notdef":
            to_unicode.setdefault(cid, ch)
    head = sub["head"]
    ascent, descent = face.metrics()
    os2 = sub["OS/2"] if "OS/2" in sub else None
    cap = getattr(os2, "sCapHeight", 0) if os2 is not None else 0
    postscript = (sub["name"].getDebugName(6) or "Font").replace(" ", "")
    tag = "".join(chr(65 + b % 26) for b in hashlib.sha1(program).digest()[:6])
    embedded = Embedded(
        name=f"/{prefix}{tag}",
        base_font=f"{tag}+{postscript}",
        program=program,
        cff="CFF " in sub,
        widths=widths,
        to_unicode=to_unicode,
        bbox=tuple(round(v * scale) for v in (head.xMin, head.yMin, head.xMax, head.yMax)),  # type: ignore[arg-type]
        ascent=round(ascent * 1000),
        descent=-round(descent * 1000),
        cap_height=round(cap * scale) if cap else round(ascent * 1000),
    )
    return embedded, cids


def _num(value: float) -> bytes:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return (text if text not in ("", "-0") else "0").encode()


def _rgb(color: str) -> Tuple[float, float, float]:
    try:
        return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]
    except (ValueError, IndexError, TypeError):  # 忽略：颜色读进来时已经校验过，这里兜底一个墨色
        return (0.1, 0.1, 0.12)


class TextContent(NamedTuple):
    content: bytes  # 未压缩的内容流；没有字时为空
    fonts: List[Union[Embedded, EmojiFont]]


def _emoji_fonts(prefix: str, pieces: Iterable[_Emoji]) -> Tuple[List[EmojiFont], Dict[Tuple[str, float], Any]]:
    """这一页的表情分进几个字体（一个最多 255 个字）。第二个是 ``{(表情, 字号): (字体名, 第几个字)}``。"""
    glyphs = {piece.key: piece.picture for piece in pieces}
    keys = sorted(glyphs)
    fonts, places = [], {}
    for start in range(0, len(keys), 255):
        part = keys[start : start + 255]
        digest = hashlib.sha1(repr(part).encode())
        for key in part:
            digest.update(glyphs[key].rgb)
        tag = "".join(chr(65 + b % 26) for b in digest.digest()[:6])
        font = EmojiFont(f"/{prefix}{tag}", [(key[0], glyphs[key]) for key in part])
        fonts.append(font)
        places.update({key: (font.name, code) for code, key in enumerate(part, 1)})
    return fonts, places


def text_content(
    strokes: Iterable[Dict[str, Any]],
    origin: Tuple[float, float] = (0.0, 0.0),
    matrix: Optional[Sequence[float]] = None,
    prefix: str = "WBt",
) -> TextContent:
    """把文字框编成一段内容流和要嵌入的字体。坐标约定和 ``inkpdf.content_stream`` 一样。"""
    strokes = [s for s in strokes if is_text(s)]
    if not strokes:
        return TextContent(b"", [])
    chain = font_chain()
    if not chain:
        log.warning("textpdf.text_content：找不到可用的字体，%d 个文字框没有导出", len(strokes))
        return TextContent(b"", [])
    pieces = layout(strokes, chain)
    if not pieces:
        return TextContent(b"", [])
    letters = [piece for piece in pieces if isinstance(piece, _Piece)]
    missing = sorted({ch for piece in letters for ch in piece.text if ord(ch) not in piece.face.cmap})
    if missing:
        log.warning(
            "textpdf.text_content：%d 个字在 %s 里都没有字形，导出成空白：%s",
            len(missing),
            [pair.regular for pair in chain],
            " ".join("U+%04X" % ord(ch) for ch in missing[:20]),
        )
    usage: Dict[Face, str] = {}
    for piece in letters:
        usage[piece.face] = usage.get(piece.face, "") + piece.text
    fonts: List[Embedded] = []
    names: Dict[Face, Tuple[str, Dict[str, int]]] = {}
    for face, chars in usage.items():
        if not face.embeddable():
            log.warning("textpdf.text_content：%s 不允许嵌入，用到它的字没有导出", face)
            continue
        try:
            embedded, cids = _embed(prefix, face, chars)
        except Exception:  # noqa: BLE001 - 一个字体截不出子集不能让整份导出失败
            log.exception("textpdf.text_content：%s 截子集失败，用到它的字没有导出", face)
            continue
        fonts.append(embedded)
        names[face] = (embedded.name, cids)
    emoji_fonts, places = _emoji_fonts(prefix, [piece for piece in pieces if isinstance(piece, _Emoji)])
    fonts.extend(emoji_fonts)
    ox, oy = origin
    out: List[bytes] = [b"q "]
    if matrix:
        out.append(b" ".join(_num(v) for v in matrix) + b" cm")
    out.append(b"\nBT\n")
    color = None
    for piece in pieces:
        if isinstance(piece, _Emoji):
            name, code = places[piece.key]
            out.append(
                b"%s %s Tf 1 0 0 -1 %s %s Tm <%02X> Tj\n"
                % (name.encode(), _num(piece.fs), _num(piece.x - ox), _num(piece.y - oy), code)
            )
            continue
        if piece.face not in names:
            continue
        name, cids = names[piece.face]
        if piece.color != color:
            r, g, b = _rgb(piece.color)
            out.append(b"%s %s %s rg %s %s %s RG\n" % tuple(_num(v) for v in (r, g, b, r, g, b)))
            color = piece.color
        if piece.fake_bold:
            out.append(b"2 Tr %s w\n" % _num(piece.fs * FAKE_BOLD))
        hexed = "".join("%04X" % cids[ch] for ch in piece.text).encode()
        out.append(
            b"%s %s Tf 1 0 0 -1 %s %s Tm <%s> Tj\n"
            % (name.encode(), _num(piece.fs), _num(piece.x - ox), _num(piece.y - oy), hexed)
        )
        if piece.fake_bold:
            out.append(b"0 Tr\n")
    out.append(b"ET\nQ\n")
    return TextContent(b"".join(out), fonts)


# ------------------------------------------------------------------ PDF 对象（pypdf）


def _to_unicode_cmap(mapping: Dict[int, str], digits: int = 4) -> bytes:
    """``digits``：一个字的编号写几位十六进制。"""
    lines_out = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<%s> <%s>" % ("0" * digits, "F" * digits),
        "endcodespacerange",
    ]
    items = sorted(mapping.items())
    for i in range(0, len(items), 100):
        block = items[i : i + 100]
        lines_out.append(f"{len(block)} beginbfchar")
        for cid, ch in block:
            lines_out.append("<%0*X> <%s>" % (digits, cid, ch.encode("utf-16-be").hex().upper()))
        lines_out.append("endbfchar")
    lines_out += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(lines_out).encode("ascii")


def _stream(writer, data: bytes, extra: Optional[Dict[str, Any]] = None):
    from pypdf.generic import NameObject, StreamObject  # noqa: WPS433

    from whiteboard import inkpdf  # noqa: WPS433 - inkpdf 也引用本模块

    obj = StreamObject()
    obj._data = inkpdf.flate(data)
    obj[NameObject("/Filter")] = NameObject("/FlateDecode")
    for key, value in (extra or {}).items():
        obj[NameObject(key)] = value
    return writer._add_object(obj)


def _emoji_font_object(writer, font: EmojiFont):
    """彩色表情的 Type 3 字体：一个字画一张图片。"""
    from pypdf.generic import (  # noqa: WPS433
        ArrayObject,
        BooleanObject,
        DictionaryObject,
        FloatObject,
        NameObject,
        NumberObject,
    )

    def dictionary(items: Dict[str, Any]) -> DictionaryObject:
        return DictionaryObject({NameObject(key): value for key, value in items.items()})

    def image(size: Tuple[int, int], space: str, data: bytes, extra: Optional[Dict[str, Any]] = None):
        head = {"/Type": NameObject("/XObject"), "/Subtype": NameObject("/Image"), "/ColorSpace": NameObject(space)}
        head.update({"/Width": NumberObject(size[0]), "/Height": NumberObject(size[1])})
        head.update({"/BitsPerComponent": NumberObject(8), "/Interpolate": BooleanObject(True)})
        return _stream(writer, data, {**head, **(extra or {})})

    glyphs, images, widths = {}, {}, []
    corners = [round(1000 * value) for _, picture in font.glyphs for value in picture.box]
    for code, (_, picture) in enumerate(font.glyphs, 1):
        left, low, right, high = (1000 * value for value in picture.box)
        images[f"/I{code}"] = image(
            picture.size, "/DeviceRGB", picture.rgb, {"/SMask": image(picture.size, "/DeviceGray", picture.alpha)}
        )
        numbers = tuple(_num(value) for value in (1000 * picture.advance, right - left, high - low, left, low))
        # d0：颜色由这个字自己定，不用文字的颜色
        glyphs[f"/e{code}"] = _stream(writer, b"%s 0 d0 q %s 0 0 %s %s %s cm /I%d Do Q" % (*numbers, code))
        widths.append(FloatObject(round(1000 * picture.advance, 2)))
    box = (min(corners[0::4]), min(corners[1::4]), max(corners[2::4]), max(corners[3::4]))
    # 0 号不用，也什么都不画：poppler（Linux 上的阅读器）按叫 m 的字的宽度估计字有多大，没有它就把表情当成另外一行，
    # 复制出来不在原来的地方
    names = [NumberObject(0), NameObject("/m"), *(NameObject(name) for name in glyphs)]
    glyphs["/m"] = _stream(writer, b"600 0 d0")
    return writer._add_object(
        dictionary(
            {
                "/Type": NameObject("/Font"),
                "/Subtype": NameObject("/Type3"),
                "/FontBBox": ArrayObject(map(NumberObject, box)),
                "/FontMatrix": ArrayObject(FloatObject(value) for value in (0.001, 0, 0, 0.001, 0, 0)),
                "/CharProcs": dictionary(glyphs),
                "/Encoding": dictionary({"/Type": NameObject("/Encoding"), "/Differences": ArrayObject(names)}),
                "/FirstChar": NumberObject(0),
                "/LastChar": NumberObject(len(widths)),
                "/Widths": ArrayObject([NumberObject(600), *widths]),
                "/Resources": dictionary({"/XObject": dictionary(images)}),
                "/ToUnicode": _stream(
                    writer, _to_unicode_cmap({code: text for code, (text, _) in enumerate(font.glyphs, 1)}, 2)
                ),
            }
        )
    )


def font_object(writer, font: Union[Embedded, EmojiFont]):
    """在 pypdf 的 ``writer`` 里建好一个字体，返回它的引用。"""
    from pypdf.generic import (  # noqa: WPS433
        ArrayObject,
        DictionaryObject,
        NameObject,
        NumberObject,
        TextStringObject,
    )

    if isinstance(font, EmojiFont):
        return _emoji_font_object(writer, font)

    def stream(data: bytes, extra: Optional[Dict[str, Any]] = None):
        return _stream(writer, data, extra)

    if font.cff:
        program = stream(font.program, {"/Subtype": NameObject("/OpenType")})
        file_key, subtype = "/FontFile3", "/CIDFontType0"
    else:
        program = stream(font.program, {"/Length1": NumberObject(len(font.program))})
        file_key, subtype = "/FontFile2", "/CIDFontType2"

    descriptor = DictionaryObject()
    descriptor.update(
        {
            NameObject("/Type"): NameObject("/FontDescriptor"),
            NameObject("/FontName"): NameObject("/" + font.base_font),
            NameObject("/Flags"): NumberObject(4),
            NameObject("/FontBBox"): ArrayObject([NumberObject(v) for v in font.bbox]),
            NameObject("/ItalicAngle"): NumberObject(0),
            NameObject("/Ascent"): NumberObject(font.ascent),
            NameObject("/Descent"): NumberObject(font.descent),
            NameObject("/CapHeight"): NumberObject(font.cap_height),
            NameObject("/StemV"): NumberObject(80),
            NameObject(file_key): program,
        }
    )
    widths = ArrayObject()
    for cid in sorted(font.widths):
        widths.append(NumberObject(cid))
        widths.append(ArrayObject([NumberObject(font.widths[cid])]))
    system_info = DictionaryObject(
        {
            NameObject("/Registry"): TextStringObject("Adobe"),
            NameObject("/Ordering"): TextStringObject("Identity"),
            NameObject("/Supplement"): NumberObject(0),
        }
    )
    cid_font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject(subtype),
            NameObject("/BaseFont"): NameObject("/" + font.base_font),
            NameObject("/CIDSystemInfo"): system_info,
            NameObject("/FontDescriptor"): writer._add_object(descriptor),
            NameObject("/W"): widths,
            NameObject("/DW"): NumberObject(1000),
        }
    )
    if not font.cff:
        cid_font[NameObject("/CIDToGIDMap")] = NameObject("/Identity")
    top = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type0"),
            NameObject("/BaseFont"): NameObject("/" + font.base_font),
            NameObject("/Encoding"): NameObject("/Identity-H"),
            NameObject("/DescendantFonts"): ArrayObject([writer._add_object(cid_font)]),
            NameObject("/ToUnicode"): stream(_to_unicode_cmap(font.to_unicode)),
        }
    )
    return writer._add_object(top)
