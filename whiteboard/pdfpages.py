"""用 pypdf 读原件、把其中几页拷贝成新的 PDF。

pypdf 的 ``add_page`` 顺着引用拷贝：页上有个链接指向第 9 页，第 9 页就整页跟过来，页数里没有它，内容却在文件里。
用户只想发一页给别人时，会多发出去。所以拷贝之前先告诉 pypdf 哪些对象不要（别的页、那些页上的批注和表单域），
再把指到那些页的链接去掉、把几页共用的资源里只有别的页用的去掉（:mod:`.pdfresources`），最后没有人指着的对象也不写进文件。
"""

from __future__ import annotations

import functools
import io
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import formfields, pdfcopy, pdfnames, pdfresources
from .annots import _get, _items
from .pdfcopy import entry, read
from .pdfresources import _number, _plain

log = logging.getLogger(__name__)

# 页面、图片上的私有数据：软件自己再编辑时用的，画出来没有它，里面却可能有整份文档的内容
_PRIVATE = ("/PieceInfo",)
# 页上指向别处的：文章串、文档分块、页内的放映步骤
_PAGE_LINKS = ("/B", "/DPart", "/PresSteps")
# 不管从哪里指过来都不跟着拷贝的
_WHOLE_FILE = ("/Page", "/Pages", "/Catalog", "/StructTreeRoot", "/StructElem", "/Outlines")
# 目录里管整份文件的几项。另外的（打开时做的动作、附件、软件自己加的）可能和页上的是同一个对象：
# 有的软件把内容一样的对象并成一个。页上用着的就要带走
_ONLY_IN_ROOT = (
    "/Pages",
    "/AcroForm",
    "/Names",
    "/Dests",
    "/Outlines",
    "/StructTreeRoot",
    "/Threads",
    "/PageLabels",
    "/OCProperties",
    "/DPartRoot",
    "/Collection",
    "/Metadata",
)
# add_page 本来就不顺着走的
_NOT_FOLLOWED = ("/Parent", "/StructParents", *_PRIVATE)
_MAX_DEPTH = 32


def open_reader(source):
    """打开一份 PDF（路径或者文件对象）来读。

    pypdf 读交叉引用流时把那个流记在缓存里。追加保存时，它的编号可以给别的对象用（macOS 的「预览」就这样给填好的
    表单域），再按这个编号去要，拿到的还是旧的那个流，填的内容就没了。所以打开以后先把它们从缓存里去掉。
    """
    pdfnames.keep_names()
    reader = _reader_class()(source)
    if reader.lost_root():
        # 目录也标成删掉的，那一段信不过。pdfium 读不到目录时不管交叉引用，照文件里有的重新列
        reader = _reader_class()(source, heed_deleted=False)
    reader.settle_numbers()
    for key, value in list(reader.resolved_objects.items()):
        if isinstance(value, dict) and value.get("/Type") == "/XRef":
            del reader.resolved_objects[key]
    return reader


@functools.lru_cache(maxsize=None)
def _reader_class():
    import pypdf  # noqa: WPS433
    from pypdf.generic import IndirectObject  # noqa: WPS433

    class Reader(pypdf.PdfReader):
        """一个编号指的是哪个对象，照屏幕上的（pdfium）来。pypdf 有两处不一样：

        - 追加保存时在交叉引用流里标成删掉的对象，pypdf 不理会，给出删掉以前的内容；屏幕上没有它。
          写成表格的交叉引用不管：那里标成删掉的，pdfium 也照样画。
        - 编号删掉以后给了别的对象，「世代」加一，引用写成 ``11 1 R``。旧的引用（``11 0 R``）可能还留着，也有的文件
          写错。pdfium 不看引用里写的世代，一个编号就是一个对象；pypdf 按写的去找，找到旧的，或者找不到、当成空的。
        """

        def __init__(self, source, heed_deleted: bool = True):
            self._heed_deleted = heed_deleted
            self._deleted: Set[int] = set()
            self._generations: Dict[int, int] = {}
            super().__init__(source)

        def _read_xref_subsections(self, idx_pairs, get_entry, used_before):
            numbers = (n for start, size in zip(idx_pairs[::2], idx_pairs[1::2]) for n in range(start, start + size))
            freed = []

            def entry(index):
                value = get_entry(index)
                if index == 0:  # 每个对象的第一项：0 是删掉的
                    number = next(numbers)
                    if value == 0:
                        freed.append(number)
                return value

            super()._read_xref_subsections(idx_pairs, entry, used_before)
            for number in freed if self._heed_deleted else ():
                # 从新往旧读，后来又用上的不算
                if number not in self.xref_objStm and not any(number in table for table in self.xref.values()):
                    self._delete(number)

        def _delete(self, number: int) -> None:
            self._deleted.add(number)
            self.xref.setdefault(0, {})[number] = 0
            self.xref_free_entry.setdefault(0, {})[number] = True

        def _rebuild_xref_table(self, stream) -> None:
            """交叉引用坏了，照文件里有的对象重新列：哪些标成删掉也就不知道了。"""
            self._deleted.clear()
            self.xref_free_entry.clear()
            super()._rebuild_xref_table(stream)

        def lost_root(self) -> bool:
            """目录，或者装着目录的对象流，标成删掉了。"""
            root = getattr(self.trailer.raw_get("/Root") if "/Root" in self.trailer else None, "idnum", None)
            return bool({root, self.xref_objStm.get(root, (None,))[0]} & self._deleted)

        def settle_numbers(self) -> None:
            """整份读完以后，定下每个编号指哪个对象。"""
            for number, (holder, _index) in list(self.xref_objStm.items()):
                if holder in self._deleted:  # 装着它的对象流删掉了
                    del self.xref_objStm[number]
                    self._delete(number)
            # 都是 0 代的不记，绝大多数文件一个也没有。写坏的表格会读出乱七八糟的世代，那里真有这个对象才算
            for generation in sorted(self.xref):
                for number, start in self.xref[generation].items() if generation else ():
                    if number not in self._deleted and self._is_at(number, start):
                        self._generations[number] = generation

        def _is_at(self, number: int, start: int) -> bool:
            self.stream.seek(start)
            try:
                return self.read_object_header(self.stream)[0] == number
            except (ValueError, pypdf.errors.PyPdfError):
                return False  # 忽略：那里不是对象，表格写坏了，这一项不算，照引用里写的去找

        def get_object(self, indirect_reference):
            ref = indirect_reference
            if isinstance(ref, IndirectObject):
                generation = self._generations.get(ref.idnum, 0)
                if generation != ref.generation and (
                    generation or ref.idnum in self.xref_objStm or ref.idnum in self.xref.get(0, ())
                ):
                    ref = IndirectObject(ref.idnum, generation, self)
            return super().get_object(ref)

    return Reader


def copy_pages(reader, sources: Iterable[Optional[int]], blank: Callable[[int], bytes] = lambda index: b""):
    """只有这几页的 PDF（pypdf 的 writer）。``sources`` 是每一页取 ``reader`` 的哪一页，None 是空白页，由
    ``blank(第几页)`` 给出一页的 PDF。页上的表单域还接着（:func:`formfields.attach`）。

    ``reader`` 里的对象会被改动，用完就不要了。
    """
    import pypdf  # noqa: WPS433
    from pypdf.generic import NameObject  # noqa: WPS433

    writer = pypdf.PdfWriter()
    sources = list(sources)
    pages = reader.pages
    chosen = {source for source in sources if source is not None}
    left_out = _Left(reader, writer, [pages[source] for source in sorted(chosen)])
    pairs = []
    for index, source in enumerate(sources):
        if source is None:
            writer.add_page(open_reader(io.BytesIO(blank(index))).pages[0])
            continue
        # 先把这一页用到的都拷贝好，add_page 就不用一层层走进去
        for key, value in pages[source].items():
            if key not in _NOT_FOLLOWED:
                pdfcopy.copied(writer, value, _NOT_FOLLOWED)
        writer.add_page(pages[source], _PRIVATE)
        # add_page 返回的在同一页拷贝两次时不一定是这一份
        page = writer.pages[index]
        if "/Resources" in pages[source]:
            # add_page 重新建了一份，名字特别的写法没有带上（pdfnames）
            page[NameObject("/Resources")] = pdfcopy.copied(writer, pages[source].raw_get("/Resources"), _NOT_FOLLOWED)
        pairs.append((page, pages[source]))
    fields = formfields.attach(writer, reader.trailer["/Root"], pairs)
    left_out.carry_layers()
    left_out.settle(pairs, fields)
    return writer


class _Left:
    """不跟着拷贝的那些对象。

    做法：先在 writer 里放占位的空对象，把它们登记成「已经拷贝过了」，pypdf 遇到指向它们的引用就不再往下走。
    全部拷贝完再把占位换掉（:meth:`settle`）：指到要的页的换成新页，别的去掉。
    以后要换的各占一个，不要的共用一个：没用上的编号在文件里也占地方。
    """

    def __init__(self, reader, writer, chosen: Sequence[Any]):
        self.reader, self.writer = reader, writer
        self.chosen = {_number(page) for page in chosen}
        self.numbers = {_number(page): page for page in reader.pages}
        self.holders: Dict[int, Optional[int]] = {}  # 占位的编号 → 原件里的编号，共用的那个是 None
        self.shared: Optional[int] = None
        root = reader.trailer["/Root"]
        others = [page for number, page in self.numbers.items() if number not in self.chosen]
        ours = {ref.idnum for page in chosen for ref in _refs(page, "/Annots")}
        # pypdf 记着原件里的哪个编号拷贝成了哪个
        self.table = writer._id_translated.setdefault(id(reader), {"PreventGC": reader})
        leave = self._leave
        for number in self.numbers:
            leave(number, number in self.chosen)
        for page in others:
            for ref in _refs(page, "/Annots"):
                if ref.idnum not in ours and _is_note(read(ref)):
                    leave(ref.idnum)
        for number, field in _fields(root):
            if number not in ours and _is_note(field):
                leave(number, entry(field, "/Kids") is not None)  # 这几页上的域的上级，接好以后要指对
        for key in _ONLY_IN_ROOT:
            value = read(root.raw_get(key)) if key in root else ()
            # 读不出来的（None）不带。空的没有东西可漏，倒可能和页上空的资源、空的批注名单是同一个。
            # 没有别的键的流也算「空」字典，不是空的
            if value is None or value or hasattr(value, "get_data"):
                leave(getattr(root.raw_get(key), "idnum", None))
        leave(_number(root))

        links = _Links([_number(page) for page in reader.pages], self.numbers, self.chosen, root)
        for page in chosen:
            links.clean(page)
        pdfresources.trim(chosen, others, root)
        self._leave_whole_file(chosen)

    def _leave(self, number: Optional[int], wanted: bool = False) -> None:
        """不拷贝原件里的这个对象。``wanted``：指向它的引用以后可能要换成别的，不是一概去掉。"""
        from pypdf.generic import NullObject  # noqa: WPS433

        if number is None or number in self.table:
            return
        if wanted or self.shared is None:
            holder = self.writer._add_object(NullObject()).idnum
            self.holders[holder] = number if wanted else None
            self.shared = self.shared if wanted else holder
        self.table[number] = holder if wanted else self.shared

    def _leave_whole_file(self, chosen: Sequence[Any]) -> None:
        """从要的页往下走一遍，把还指得到的别的页、结构树一类的也留下。有的页删掉了、不在页面树里，还有批注指着它。"""
        seen: Set[int] = set()
        waiting = list(chosen)
        while waiting:
            item = waiting.pop()
            for key, value in item.items() if isinstance(item, dict) else enumerate(item):
                if isinstance(item, dict) and key in _NOT_FOLLOWED:
                    continue
                number = getattr(value, "idnum", None)
                if number is not None:
                    if number in self.table or number in seen:
                        continue
                    seen.add(number)
                    value = value.get_object()
                    # 有的页没有写类型；批注也有 /Contents，那是文字
                    if isinstance(value, dict) and (
                        _get(value, "/Type") in _WHOLE_FILE or isinstance(_get(value, "/Contents"), (dict, list))
                    ):
                        self._leave(number)
                        continue
                if isinstance(value, (dict, list)):
                    waiting.append(value)

    def carry_layers(self) -> None:
        """图层的开关写在目录里：不带上，屏幕上藏着的图层在导出的文件里就显示出来。只带这几页用到的图层。

        图层的名单（/Order）不带，里面有别的页的图层名、分组名。
        """
        from pypdf.generic import DictionaryObject, NameObject  # noqa: WPS433

        layers = entry(self.reader.trailer["/Root"], "/OCProperties")
        used = [ref for ref in _refs(layers, "/OCGs") if ref.idnum in self.table]
        if not used:
            return
        for ref in _refs(layers, "/OCGs"):
            self._leave(ref.idnum)
        shown = entry(layers, "/D")
        copies = []
        for source, keys in ((layers, ("/OCGs",)), (shown, ("/BaseState", "/ON", "/OFF", "/AS"))):
            keys = [key for key in keys if entry(source, key) is not None]
            copies.append(
                DictionaryObject(
                    (NameObject(key), pdfcopy.copied(self.writer, entry(source, key), lenient=True)) for key in keys
                )
            )
        copies[0][NameObject("/D")] = copies[1]
        self.writer.root_object[NameObject("/OCProperties")] = self.writer._add_object(copies[0])

    def settle(self, pairs: Sequence[Tuple[Any, Any]], fields: Dict[int, Any]) -> None:
        """``pairs`` 是 (新的一页, 原件的一页)，``fields`` 是接好的表单域：原件里的对象（id）→ 新的编号。"""
        places: Dict[int, Any] = {}
        for page, source in pairs:
            places.setdefault(_number(source), page.indirect_reference)
        for number in self.holders.values():
            if number is not None and number not in places and number not in self.numbers:
                ref = fields.get(id(self.reader.get_object(number)))
                if ref is not None:
                    places[number] = ref
        objects = self.writer._objects
        for item in objects:
            if isinstance(item, (dict, list)):
                self._replace(item, places)
        # 没有人指着的（占位的，还有 pypdf 拷贝了又没用上的）不写进文件
        used = _reachable([self.writer.root_object, self.writer._info])
        for index, item in enumerate(objects):
            if item is not None and index + 1 not in used:
                objects[index] = None

    def _replace(self, item, places: Dict[int, Any]) -> None:
        waiting = [item]
        while waiting:
            item = waiting.pop()
            # 数组从后往前，去掉一项不影响前面的
            for key, value in list(item.items()) if isinstance(item, dict) else [*enumerate(item)][::-1]:
                if isinstance(value, (dict, list)):
                    waiting.append(value)
                    continue
                holder = getattr(value, "idnum", None)
                if holder is None or holder not in self.holders:
                    continue
                if self.holders[holder] in places:
                    item[key] = places[self.holders[holder]]
                else:
                    del item[key]


class _Links:
    """把页上的链接改成只指向要的页；指到别的页的去掉目标，链接框留着。网址、别的文件不动。"""

    def __init__(self, order: List[int], pages: Dict[int, Any], chosen: Set[int], root):
        self.order, self.pages, self.chosen, self.root = order, pages, chosen, root
        self.names: Optional[Dict[Any, Any]] = None
        self.done: Dict[int, Any] = {}

    def clean(self, page) -> None:
        for key in _PAGE_LINKS:
            page.pop(key, None)
        for item in [page, *_items(page)]:
            if not isinstance(item, dict):
                continue
            if "/Dest" in item:
                self._put(item, "/Dest", self.target(item["/Dest"]))
            for key in ("/A", "/PA"):
                if key in item:
                    self._put(item, key, self.action(item[key]))
            events = _get(item, "/AA")
            for key in list(events) if isinstance(events, dict) else ():
                self._put(events, key, self.action(events[key]))

    @staticmethod
    def _put(item, key: str, value) -> None:
        from pypdf.generic import NameObject  # noqa: WPS433

        if value is None:
            del item[key]
        else:
            item[NameObject(key)] = _pointer(value)

    def action(self, action, depth: int = 0) -> Any:
        """留下的动作；整个不要的是 None。``/Next`` 是接着做的一个或者几个。"""
        from pypdf.generic import ArrayObject, NameObject  # noqa: WPS433

        action = action.get_object() if action is not None else None
        if not isinstance(action, dict) or depth > _MAX_DEPTH:
            return None
        if id(action) in self.done:
            return self.done[id(action)]
        self.done[id(action)] = None  # 绕成圈的到这里为止
        after = _get(action, "/Next")
        after = [self.action(item, depth + 1) for item in (after if isinstance(after, list) else [after])]
        after = [item for item in after if item is not None]
        kind = _get(action, "/S")
        keep = kind != "/GoToDp" and not (kind == "/Thread" and "/F" not in action)
        if kind == "/GoTo":
            target = self.target(_get(action, "/D"))
            keep = target is not None
            if keep:
                action[NameObject("/D")] = target
            action.pop("/SD", None)  # 同一个地方在结构树里的写法
        if not keep and after:  # 这一个不要了，后面的接着做
            action, *after = after
            keep = True
            rest = _get(action, "/Next")
            rest = [item.get_object() for item in (rest if isinstance(rest, list) else [rest]) if item is not None]
            after = [*rest, *after]
        if keep:
            action.pop("/Next", None)
            if after:
                action[NameObject("/Next")] = (
                    _pointer(after[0]) if len(after) == 1 else ArrayObject(map(_pointer, after))
                )
        self.done[id(action)] = action if keep else None
        return self.done[id(action)]

    def target(self, place) -> Any:
        """跳到哪里，写成 ``[页, 怎么显示……]``；不是要的页、找不到的是 None。"""
        from pypdf.generic import ArrayObject, NameObject  # noqa: WPS433

        place = place.get_object() if place is not None else None
        for _ in range(4):  # 名字 → 字典 → 数组
            if isinstance(place, dict):
                place = _get(place, "/D")
            elif isinstance(place, (str, bytes)):
                place = self._named(place)
        if not isinstance(place, list) or not place:
            return None
        number = getattr(place[0], "idnum", None)
        if isinstance(place[0], int) and 0 <= place[0] < len(self.order):  # 有的文件写第几页
            number = self.order[place[0]]
        if number not in self.chosen:
            return None
        view = [item.get_object() for item in list(place)[1:]]
        view = [item for item in view if not isinstance(item, (dict, list))]
        return ArrayObject([self.pages[number].indirect_reference, *(view or [NameObject("/Fit")])])

    def _named(self, name) -> Any:
        """目录里登记的命名目标。"""
        if self.names is None:
            self.names = {}
            old = entry(self.root, "/Dests")
            for key, value in old.items() if isinstance(old, dict) else ():
                self.names[_plain(key).lstrip(b"/")] = value
            waiting, seen = [entry(entry(self.root, "/Names"), "/Dests")], set()
            while waiting:
                node = waiting.pop()
                if not isinstance(node, dict) or id(node) in seen:
                    continue
                seen.add(id(node))
                kids, names = entry(node, "/Kids"), entry(node, "/Names")
                waiting.extend(read(kid) for kid in kids or () if isinstance(kids, list))
                if isinstance(names, list):
                    for key, value in zip(names[::2], names[1::2]):
                        key = read(key)
                        if isinstance(key, (str, bytes)):
                            self.names[_plain(key).lstrip(b"/")] = value
        found = self.names.get(_plain(name).lstrip(b"/"))
        return read(found) if found is not None else None


# ------------------------------------------------------------ 小工具


def _pointer(item) -> Any:
    """有编号的写成引用，不然同一个对象会写成两份。"""
    ref = getattr(item, "indirect_reference", None)
    return ref if ref is not None else item


def _reachable(items: Iterable[Any]) -> Set[int]:
    """从这些对象出发指得到的编号，包括它们自己的。"""
    waiting = [item for item in items if item is not None]
    found = {number for number in map(_number, waiting) if number is not None}
    waiting = [item.get_object() for item in waiting]
    while waiting:
        item = waiting.pop()
        for value in item.values() if isinstance(item, dict) else item:
            number = getattr(value, "idnum", None)
            if number is not None:
                if number in found:
                    continue
                found.add(number)
                value = value.get_object()
            if isinstance(value, (dict, list)):
                waiting.append(value)
    return found


def _is_note(item) -> bool:
    """是批注或者表单域，读不出来的（None）也算。名单里旧的编号后来可能给了别的东西，页上正画着它。"""
    return item is None or isinstance(item, dict) and any(key in item for key in ("/Rect", "/Kids", "/Parent", "/T"))


def _refs(page, key: str) -> List[Any]:
    items = entry(page, key)
    return [item for item in items if hasattr(item, "idnum")] if isinstance(items, list) else []


def _fields(root) -> List[Tuple[int, Any]]:
    """表单里从上到下所有的表单域：``(编号, 它)``。"""
    found: List[Tuple[int, Any]] = []
    seen: Set[int] = set()
    waiting = _refs(entry(root, "/AcroForm"), "/Fields")
    while waiting:
        ref = waiting.pop()
        if ref.idnum not in seen:
            seen.add(ref.idnum)
            found.append((ref.idnum, read(ref)))
            waiting.extend(_refs(found[-1][1], "/Kids"))
    return found
