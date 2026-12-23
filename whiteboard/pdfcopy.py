"""把 pypdf 读到的对象拷贝进 pypdf 的 writer，不用递归。

pypdf 自己的 ``clone`` 每遇到一个引用就往里再走一层。几百页、页页有链接的文档，从第一页顺着链接能一直走到最后一页，
层数超过 Python 的上限（1000）就报错，导不出来。上限不能随便调大：每一层都占线程的栈，栈用完整个应用会退出。
这里用一个队列：先给每个对象留好编号，再逐个填内容，链接多长都只有一层。
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any, Collection, Deque, Tuple

log = logging.getLogger(__name__)

_TREE_DEPTH = 1024  # 和 pdfium 一样


def flatten(document) -> None:
    """把 ``document``（reader 或者 writer）的页面树理成一串页。加密的要先解开。

    一份一份接起来的 PDF，页面树可以有几百层；pypdf 默认只认 100 层，屏幕上（pdfium）看得到。它理页面树不用递归，调大没有危险。
    """
    from pypdf import apply_configuration  # noqa: WPS433

    with apply_configuration(page_tree_maximum_depth=_TREE_DEPTH):
        document._flatten()


def read(item) -> Any:
    """``item`` 是引用时，它指的对象；不是引用的原样返回。写坏了、读不出来时是 None，每个对象记一行日志。

    只用在选中的页以外：别处坏了一个对象，不该让好的页也导不出来。页上的东西读不出来要报错，不能悄悄少内容。
    """
    if not hasattr(item, "idnum"):
        return item
    unreadable = item.pdf.__dict__.setdefault("unreadable", set())  # 几处都指着它时，只试一次、只说一次
    if item.idnum in unreadable:
        return None
    try:
        return item.get_object()
    except Exception as exc:  # noqa: BLE001 - 写坏的样子多，pypdf 抛出的也各种各样
        unreadable.add(item.idnum)
        log.warning("pdfcopy.read：%d 号对象读不出来，导出的文件不带它：%s", item.idnum, exc)
        return None


def entry(obj, key: str) -> Any:
    """字典里的一项，用 :func:`read` 读；没有、写成 null、``obj`` 不是字典的都是 None。"""
    from pypdf.generic import NullObject  # noqa: WPS433

    value = read(obj.raw_get(key)) if isinstance(obj, dict) and key in obj else None
    return None if isinstance(value, NullObject) else value


def copied(writer, value, ignore: Collection[str] = (), lenient: bool = False) -> Any:
    """``value`` 在 ``writer`` 里的那一份，连同它指得到的一切。引用还是引用，字典、数组是新的，数字、名字直接用原来的。

    ``ignore`` 里的键不拷贝，哪一层都是。已经拷贝过的不再拷贝，用 pypdf 自己的记录（``_id_translated``），
    之后 pypdf 遇到同一个引用也不会再往里走。

    ``lenient``：里面读不出来的写成 null（:func:`read`），不然抛出。
    """
    from pypdf.generic import (  # noqa: WPS433
        ArrayObject,
        DictionaryObject,
        IndirectObject,
        NameObject,
        NullObject,
        StreamObject,
    )

    waiting: Deque[Tuple[Any, Any]] = deque()  # (原来的, 还没填内容的新的)

    def started(item) -> Any:
        """同一类的空对象，排上队等着填。"""
        if isinstance(item, DictionaryObject):
            new = item._new_for_clone()
            if isinstance(item, StreamObject):
                new._data = item._data
                new.decoded_self = None
        elif isinstance(item, ArrayObject):
            new = ArrayObject()
        else:
            return item
        waiting.append((item, new))
        return new

    def reference(ref) -> Any:
        if ref.pdf is writer:
            return ref
        table = writer._id_translated.setdefault(id(ref.pdf), {"PreventGC": ref.pdf})
        if ref.idnum not in table:
            # 只认编号，不认世代：pdfpages.open_reader 打开的文件，一个编号就是一个对象
            item = read(ref) if lenient else ref.get_object()
            new = started(NullObject() if item is None else item)
            if new is item:  # 单独占一个编号的数字、字符串：编号记在对象身上，两边不能是同一个
                new = item.clone(writer)
            table[ref.idnum] = writer._add_object(new).idnum
        return IndirectObject(table[ref.idnum], 0, writer)

    def one(item) -> Any:
        if isinstance(item, IndirectObject):
            return reference(item)
        if isinstance(item, StreamObject):  # 流只能靠引用来用
            return writer._add_object(started(item))
        return started(item)

    result = one(value)
    while waiting:
        item, new = waiting.popleft()
        if isinstance(item, DictionaryObject):
            for key, inner in item.items():
                if key not in ignore:
                    new[key] = one(inner)
        else:
            new.extend([one(inner) for inner in item])
    return result


def whole(reader):
    """整份拷贝：等于 ``PdfWriter(clone_from=reader)``，目录、文档信息、文件标识都在。"""
    import pypdf  # noqa: WPS433
    from pypdf.generic import ArrayObject, NameObject  # noqa: WPS433

    writer = pypdf.PdfWriter()
    writer._objects.clear()  # 它自己先建好的空目录、文档信息不要
    writer._info_obj = None
    root = reader.root_object
    root = copied(writer, getattr(root, "indirect_reference", None) or root)
    writer._root_object = root.get_object()
    if writer._root_object.indirect_reference is None:
        writer._add_object(writer._root_object)
    writer._pages = writer._root_object.raw_get("/Pages")
    # 和 pypdf 一样把页面树压成一层，继承来的内容写到每一页上
    flatten(writer)
    for page in writer.flattened_pages:
        writer._replace_object(page.indirect_reference.idnum, page)
        page[NameObject("/Parent")] = writer._pages
    tree = writer._pages.get_object()
    tree[NameObject("/Kids")] = ArrayObject(page.indirect_reference for page in writer.flattened_pages)
    info = reader._info
    if info is not None:
        info = copied(writer, getattr(info, "indirect_reference", None) or info)
        writer._info_obj = writer._add_object(info.get_object())
    if isinstance(reader._ID, ArrayObject):
        writer._ID = copied(writer, reader._ID)
    return writer
