"""只导出几页时，去掉资源里只有别的页用的图片、字体、图层……。

很多软件让所有的页共用一份资源，每一页都登记着整份文档的图片；有的还把每页包成一个表单，表单共用一份资源。
只带走要的页，别的页的图片也会跟着出去。所以先看要的页画了什么，凡是写成 ``/名字`` 的都算用到，再把没用到、
别的页又登记着的去掉。

**拿不准的一律留下**：多带了是泄露一点，少带了是用户要的页上缺东西。所以：

- 一个表单自己的资源里没有它用的名字时，阅读器会到外层、页面的资源里找，各家找的次序不一样。
  这样的名字在哪一层登记着都算用到。
- 默认的色彩空间（``/DefaultRGB`` 一类）不用写名字就生效，总是留下。
- 只要有一段内容解不开，就不知道它用了什么，什么都不去掉，记日志。

资源里的一样东西读不出来时，这里当成没有（:func:`pdfcopy.read`）。要的页用着它的话，拷贝时会报错。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import formfields, pdfnames
from .annots import _kind
from .pdfcopy import entry, read

log = logging.getLogger(__name__)

_NAME = re.compile(rb"/([^/\x00\t\n\x0c\r ()<>\[\]{}%]*)")
_CUT = re.compile(rb"[\x80\xff]")
# 资源的各类；另外的（/ProcSet、软件自己加的）不动
_KINDS = ("/XObject", "/Font", "/Pattern", "/ExtGState", "/ColorSpace", "/Shading", "/Properties")
# 从图片、渐变、表单的这几项里能走到色彩空间
_TO_SPACES = ("/ColorSpace", "/CS", "/Shading", "/Group", "/SMask", "/Mask", "/G")


def trim(pages: Sequence[Any], others: Sequence[Any], root) -> None:
    """``pages`` 是要的页，``others`` 是别的页，``root`` 是目录，都是原件里的，会被改动。"""
    if not others:
        return
    drawn = _Drawn(root)
    for page in pages:
        drawn.add_page(page)
    if not drawn.follow():
        log.warning("pdfresources.trim：有内容流解不开，资源照原样带上，导出的文件里可能有没选的页的图片、文字")
        return
    spare = [
        (shelf.entries, name, _mark(shelf.entries.raw_get(name)))
        for shelf in drawn.shelves.values()
        for plain, name in shelf.names.items()
        if plain not in shelf.used
    ]
    if not spare:
        return
    strange = _registered(others, {mark for _entries, _name, mark in spare})
    for entries, name, mark in spare:
        if mark in strange:
            del entries[name]


class _Shelf:
    """资源里的一类（比如所有的图片）。几份资源可以共用同一个。"""

    def __init__(self, entries):
        self.entries = entries
        names = {_plain(name)[1:]: name for name in entries}
        # 直接写着 0x80、0xFF 的名字，pdfium 读到那里就停，和内容流里的不好比，算用到
        self.names = {name: key for name, key in names.items() if not _CUT.search(name)}
        self.odd = [entries.raw_get(key) for name, key in names.items() if _CUT.search(name)]
        self.used: Set[bytes] = set()


class _Drawn:
    """要的页画了哪些资源。

    一样东西（内容流、表单、一份资源）不管用到几次都只看一次：有的文件上万个表单共用一份登记了全部的资源。
    """

    def __init__(self, root):
        self.form = entry(root, "/AcroForm")
        self.above: Optional[Dict[int, Any]] = None
        self.shelves: Dict[int, _Shelf] = {}
        self.of_kind: Dict[str, Dict[int, _Shelf]] = {kind: {} for kind in _KINDS}
        self.scopes: Dict[int, Dict[str, _Shelf]] = {}
        # 自己的资源里没有的名字，在哪里登记着都算
        self.loose: Dict[str, Set[bytes]] = {kind: set() for kind in _KINDS}
        self.seen: Set[int] = set()
        self.read: Set[Tuple[int, int]] = set()
        self.waiting: List[Tuple[Any, Dict[str, _Shelf]]] = []

    def add_page(self, page) -> None:
        from . import docs  # noqa: WPS433 - docs 间接用到这个模块

        scope = self._scope(entry(page, "/Resources"))
        self._spaces(entry(page, "/Group"))
        self.waiting.extend((stream, scope) for stream in docs._content_streams(page))
        for item in _notes(page):
            above = []
            if _kind(item) == "/Widget":
                self._add_form()
                above = formfields._parents(item, self.above or {})
            for node in (item, *above):
                self._default_text(node)
                for look in _looks(node):
                    self._draw(look)

    def _add_form(self) -> None:
        """有表单域时会带上表单的默认资源。里面的字体在用户填字时才用到，都留下。"""
        if self.above is not None:
            return
        listed = entry(self.form, "/Fields")
        self.above = formfields._above([read(item) for item in listed] if isinstance(listed, list) else [])
        self._default_text(self.form)
        shelf = self._scope(entry(self.form, "/DR")).get("/Font")
        for name in list(shelf.names) if shelf else ():
            self._use("/Font", shelf, name)

    def _default_text(self, item) -> None:
        text = entry(item, "/DA")
        for name in _names(_plain(text)) if isinstance(text, (str, bytes)) else ():
            self._loosen("/Font", name)

    def follow(self) -> bool:
        """一直看到没有新的为止。有解不开的内容流时返回 False。"""
        from . import docs  # noqa: WPS433

        while self.waiting:
            stream, scope = self.waiting.pop()
            if (id(stream), id(scope)) in self.read:
                continue
            self.read.add((id(stream), id(scope)))
            parts, sound = docs._decoded([stream])  # 一次解一段，用完就放掉
            if parts is None or not sound:
                return False
            for name in _names(parts[0]):
                for kind in _KINDS:
                    shelf = scope.get(kind)
                    mine = shelf is not None and name in shelf.names
                    if mine:
                        self._use(kind, shelf, name)
                    # 批注外观、Type 3 字体里的内嵌图（BI … EI），pdfium 到页面的资源里找色彩空间，不看它们自己这份
                    if not mine or kind == "/ColorSpace":
                        self._loosen(kind, name)
        return True

    def _scope(self, resources) -> Dict[str, _Shelf]:
        if not isinstance(resources, dict):
            return self.scopes.setdefault(0, {})
        if id(resources) not in self.scopes:
            scope = self.scopes[id(resources)] = {}
            for kind in _KINDS:
                entries = entry(resources, kind)
                if isinstance(entries, dict):
                    scope[kind] = self._shelf(kind, entries)
        return self.scopes[id(resources)]

    def _shelf(self, kind: str, entries) -> _Shelf:
        shelf = self.shelves.get(id(entries))
        if shelf is None:
            shelf = self.shelves[id(entries)] = _Shelf(entries)
            for value in shelf.odd:
                self._open(kind, value)
        if id(entries) not in self.of_kind[kind]:
            self.of_kind[kind][id(entries)] = shelf
            always = [name for name in shelf.names if name.startswith(b"Default")] if kind == "/ColorSpace" else []
            for name in [*always, *(shelf.names.keys() & self.loose[kind])]:
                self._use(kind, shelf, name)
        return shelf

    def _loosen(self, kind: str, name: bytes) -> None:
        if name in self.loose[kind]:
            return
        self.loose[kind].add(name)
        for shelf in list(self.of_kind[kind].values()):
            if name in shelf.names:
                self._use(kind, shelf, name)

    def _use(self, kind: str, shelf: _Shelf, name: bytes) -> None:
        if name not in shelf.used:
            shelf.used.add(name)
            self._open(kind, shelf.entries.raw_get(shelf.names[name]))

    def _open(self, kind: str, value) -> None:
        value = read(value)
        if kind not in ("/Font", "/Properties"):
            self._spaces(value)
        for item in _DRAWING.get(kind, _nothing)(value):
            self._draw(item)

    def _draw(self, item) -> None:
        """画了一个表单、图案、批注外观，或者一个 Type 3 字体（它的每个字都是一段内容）。"""
        if id(item) in self.seen:
            return
        self.seen.add(id(item))
        self._spaces(item)
        scope = self._scope(entry(item, "/Resources"))
        glyphs = entry(item, "/CharProcs")
        streams = [read(glyph) for glyph in glyphs.values()] if isinstance(glyphs, dict) else [item]
        self.waiting.extend((stream, scope) for stream in streams if hasattr(stream, "get_data"))

    def _spaces(self, item) -> None:
        """图片、渐变的色彩空间可以写成资源里的名字，一个色彩空间也可以建在另一个上面。"""
        waiting, seen = [item], set()
        while waiting:
            item = waiting.pop()
            if isinstance(item, str):
                self._loosen("/ColorSpace", _plain(item)[1:])
            elif id(item) not in seen:
                seen.add(id(item))
                if isinstance(item, list):
                    waiting.extend(read(value) for value in item)
                elif isinstance(item, dict):
                    waiting.extend(value for value in (entry(item, key) for key in _TO_SPACES) if value is not None)


def _registered(pages: Iterable[Any], wanted: Set[Any]) -> Set[Any]:
    """``wanted``（:func:`_mark`）里，这些页登记着的，包括它们的表单、批注外观里登记的。

    先看各页自己的资源，通常这样就找齐了；还有没找到的才一层层往里看，那要把别的页的东西也读进来。
    """
    found: Set[Any] = set()
    seen: Set[int] = set()
    level = [entry(page, "/Resources") for page in pages]
    more = [look for page in pages for item in _notes(page) for look in _looks(item)]
    while level and len(found) < len(wanted):
        inside = more
        found.update({_mark(item) for item in inside if _number(item) is not None} & wanted)
        more = []
        for resources in level:
            for kind in _KINDS:
                entries = entry(resources, kind)
                if not isinstance(entries, dict) or id(entries) in seen:
                    continue
                seen.add(id(entries))
                found.update({_mark(value) for value in entries.values()} & wanted)
                if kind in _DRAWING:
                    inside.extend((kind, value) for value in entries.values())
        if len(found) == len(wanted):
            break
        level = []
        for item in inside:
            for owner in _DRAWING[item[0]](read(item[1])) if isinstance(item, tuple) else [item]:
                if id(owner) not in seen:
                    seen.add(id(owner))
                    level.append(entry(owner, "/Resources"))
        level = [resources for resources in level if isinstance(resources, dict)]
    return found


def _notes(page) -> List[Any]:
    """页上的批注，读不出来的是 None。"""
    notes = entry(page, "/Annots")
    return [read(item) for item in notes] if isinstance(notes, list) else []


def _mark(value) -> Any:
    """同一样东西的记号：有编号的是编号，直接写在字典里的看内容（几页各抄一份的也算同一样）。"""
    number = getattr(value, "idnum", None) or _number(value)
    return number if number is not None else repr(value)


def _number(item) -> Optional[int]:
    return getattr(getattr(item, "indirect_reference", None), "idnum", None)


def _names(data: bytes) -> Set[bytes]:
    names = {match.group(1) for match in _NAME.finditer(data)}
    return {pdfnames.plain(name) for name in names}


def _plain(name) -> bytes:
    """名字、字符串的原始字节，拿来比是不是同一个。"""
    if isinstance(name, bytes):
        return bytes(name)
    raw = getattr(name, "original_bytes", None)
    return raw if isinstance(raw, bytes) else str(name).encode("utf-8", "surrogateescape")


def _nothing(_value) -> List[Any]:
    return []


def _form_of(value) -> List[Any]:
    return [value] if hasattr(value, "get_data") and entry(value, "/Subtype") != "/Image" else []


def _glyphs_of(value) -> List[Any]:
    return [value] if isinstance(entry(value, "/CharProcs"), dict) else []


def _of_state(value) -> List[Any]:
    """图形状态里的软蒙版（一个表单）和字体。"""
    mask, font = entry(value, "/SMask"), entry(value, "/Font")
    mask = entry(mask, "/G") if isinstance(mask, dict) else None
    font = read(font[0]) if isinstance(font, list) and font else None
    return [*_form_of(mask), *_glyphs_of(font)]


# 资源里哪几类本身又是内容流
_DRAWING = {"/XObject": _form_of, "/Pattern": _form_of, "/ExtGState": _of_state, "/Font": _glyphs_of}


def _looks(item) -> List[Any]:
    """批注的各种外观，和按钮上的图标（都是表单）。"""
    found = []
    for holder in (entry(item, "/AP"), entry(item, "/MK")):
        for value in holder.values() if isinstance(holder, dict) else ():
            value = read(value)
            if hasattr(value, "get_data"):
                found.append(value)
            elif isinstance(value, dict):
                found.extend(look for look in (read(v) for v in value.values()) if hasattr(look, "get_data"))
    return found
