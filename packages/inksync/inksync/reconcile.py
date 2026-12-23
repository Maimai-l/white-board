"""同一份数据有两个版本时怎样合到一起：另存的几份白板、``space.json`` 里的名单。都是纯函数。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def merge_strokes(old: Any, new: Any) -> Optional[List[Dict[str, Any]]]:
    """别处改过的两份笔画（文件里的原样）合成一份：``new`` 整份，加上只在 ``old`` 里有的。

    同一笔两边不同时用后来的（挪动、擦掉一块）；文字框里的字少了，或者结构认不出来，返回 None，
    调用方把两份分开留。"""
    if not isinstance(old, list) or not isinstance(new, list):
        return None
    found: Dict[str, Dict[str, Any]] = {}
    for stroke in new:
        if not isinstance(stroke, dict) or not isinstance(stroke.get("id"), str) or stroke["id"] in found:
            return None
        found[stroke["id"]] = stroke
    out = list(new)
    for stroke in old:
        if not isinstance(stroke, dict) or not isinstance(stroke.get("id"), str):
            return None
        now = found.get(stroke["id"])
        if now is None:
            out.append(stroke)
        elif not _text_grew(stroke.get("x"), now.get("x")):
            return None
    return out


def _text_grew(old: Any, new: Any) -> bool:
    """``old`` 里的字在 ``new`` 里都还在，先后也没变。"""
    if old == new:
        return True
    if not isinstance(old, str) or not isinstance(new, str):
        return False
    rest = iter(new)
    return all(char in rest for char in old)


def merge_value(base: Any, value: Any, current: Any) -> Any:
    """把 ``base`` 改成 ``value`` 的这次改动放到 ``current`` 上。

    名单（全是字符串的列表）只加上新加的、去掉删掉的，加在最前面的仍在最前面；别的直接用 ``value``。"""
    before, now = ([] if item is None else item for item in (base, current))
    if not all(isinstance(item, list) and all(isinstance(x, str) for x in item) for item in (before, value, now)):
        return value
    first = next((i for i, item in enumerate(value) if item in before), len(value))
    leading = value[:first]
    kept = [item for item in now if item not in leading and (item in value or item not in before)]
    added = [item for item in value[first:] if item not in before and item not in kept]
    return leading + kept + added
