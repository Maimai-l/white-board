"""一页一页拼 PDF 时，把这几页上的表单域接回去。

pypdf 的 ``add_page`` 只带走页面和页面上的批注：目录里的表单（AcroForm）没有了，表单域和上级的联系也断了，
而名字、填的值、字体常常写在上级里。没有 AcroForm，Chrome 一类的阅读器就不画表单域，也填不了。

表单在目录里，管着整份文件，里面读不出来的（:func:`pdfcopy.read`）不带，别的照常。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Tuple

from . import pdfcopy
from .annots import _items, _kind
from .pdfcopy import entry, read

log = logging.getLogger(__name__)

# 表单里不带走的：/Fields 重新列；计算次序和 XFA 说的是整份表单，缺了页就对不上，
# 带着它们，阅读器会按缺掉的域重新算、或者不看页面另画一份
_WHOLE_FORM = ("/Fields", "/CO", "/XFA")
# 上级里不带走的：这几项指回别的页
_LINKS = ("/Parent", "/Kids", "/P")
_MAX_DEPTH = 32  # 和 pdfium 一样，再深的它也不看


def attach(writer, root, pages: Iterable[Tuple[Any, Any]]) -> Dict[int, Any]:
    """``pages`` 是 ``(writer 里的一页, 它来自原件的哪一页)``，``root`` 是原件的目录。

    只带这几页上的表单域，和它们各级上级里除了联系以外的内容。这几页上没有表单域、原件没有写表单的，什么都不加。
    返回带上了哪些：原件里的表单域、上级（对象的 id）→ writer 里的编号。
    """
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject  # noqa: WPS433

    whole = entry(root, "/AcroForm")
    if not isinstance(whole, DictionaryObject):
        return {}
    listed = entry(whole, "/Fields")
    listed = [read(item) for item in listed] if isinstance(listed, list) else []
    above = _above(listed)
    kept: Dict[int, Any] = {}  # 原件里的表单域、上级（对象的 id）→ writer 里的编号
    parents: Dict[int, Tuple[Any, List[Any]]] = {}  # 上级 → (它, 它下面接着的那些)，都是原件里的
    for page, source in pages:
        for index, (item, original) in enumerate(zip(_items(page), _items(source))):
            if _kind(original) != "/Widget" or id(original) in kept:  # 几页共用的只接一次
                continue
            ref = getattr(item, "indirect_reference", None)
            if ref is None:  # 直接写在 /Annots 里的：要给它一个编号，表单才指得到它
                ref = page["/Annots"][index] = writer._add_object(item)
            kept[id(original)] = ref
            node = original
            for parent in _parents(original, above):
                done = id(parent) in kept
                if not done:
                    kept[id(parent)] = writer._add_object(DictionaryObject())
                if "/Parent" in node:  # 原来没写的也不补：写了反而画得和屏幕上不一样
                    ref.get_object()[NameObject("/Parent")] = kept[id(parent)]
                parents.setdefault(id(parent), (parent, []))[1].append(node)
                if done:
                    break  # 再上面的，前一个域已经接好了
                node, ref = parent, kept[id(parent)]
    for parent, below in parents.values():
        _copy_parent(writer, parent, below, kept)
    if not kept:
        return kept
    form = DictionaryObject()
    for key, value in whole.items():
        if key not in _WHOLE_FORM:
            form[key] = pdfcopy.copied(writer, value, lenient=True)
    # 原件没有列进去的也不列：有的是没有名字、没有类型的，列进去阅读器就按表单域重新画，和屏幕上不一样
    form[NameObject("/Fields")] = ArrayObject(kept[id(field)] for field in listed if id(field) in kept)
    writer.root_object[NameObject("/AcroForm")] = writer._add_object(form)
    return kept


def _copy_parent(writer, parent, below: List[Any], kept: Dict[int, Any]) -> None:
    """上级里除了联系以外的内容照抄；下面接的按原来的先后：单选按钮选了哪个，pdfium 是按第几个记的。"""
    from pypdf.generic import ArrayObject, NameObject  # noqa: WPS433

    kids = entry(parent, "/Kids")
    kids = [read(kid) for kid in kids] if isinstance(kids, list) else []
    places = {id(kid): place for place, kid in enumerate(kids)}
    below.sort(key=lambda node: places.get(id(node), len(places)))
    copy = kept[id(parent)].get_object()
    for key, value in parent.items():
        if key not in _LINKS:
            copy[key] = pdfcopy.copied(writer, value, _LINKS, lenient=True)
    copy[NameObject("/Kids")] = ArrayObject(kept[id(node)] for node in below)


def _above(listed: List[Any]) -> Dict[int, Any]:
    """从 /Fields 往下走，``{表单域（对象的 id）: 列着它的上级}``。有的文件只有上级列着它，它自己没写 /Parent。"""
    found: Dict[int, Any] = {}
    waiting = [item for item in listed if isinstance(item, dict)]
    seen = {id(item) for item in waiting}
    while waiting:
        parent = waiting.pop()
        kids = entry(parent, "/Kids")
        for kid in kids if isinstance(kids, list) else ():
            kid = read(kid)
            if isinstance(kid, dict) and id(kid) not in seen:
                seen.add(id(kid))
                found[id(kid)] = parent
                waiting.append(kid)
    return found


def _parents(item, above: Dict[int, Any]) -> List[Any]:
    """一个表单域的各级上级，从近到远。绕成圈的、深得离谱的到那里为止，记日志。"""
    chain: List[Any] = []
    seen = {id(item)}
    parent = entry(item, "/Parent") or above.get(id(item))
    while isinstance(parent, dict):
        if id(parent) in seen or len(chain) >= _MAX_DEPTH:
            log.info("formfields._parents：表单域的上级绕成了圈，或者太深，只接前 %d 级", len(chain))
            break
        seen.add(id(parent))
        chain.append(parent)
        parent = entry(parent, "/Parent") or above.get(id(parent))
    return chain
