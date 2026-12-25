"""内容种类登记表（服务端）：白板上的一样东西是哪一种，每种怎么校验、存进文件写哪几项。

收操作、读文件、写文件都按 ``tool`` 查这张表。inksync 自己的两种（笔迹、文字）在 models.py 里登记。
白板应用另外要导出，加一种新内容在 ``whiteboard/contentkinds.py`` 里登记，那里会连同这张表一起登记。
页面那边的表是 ``web/kinds.js``。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple


class Kind(NamedTuple):
    name: str
    tools: Tuple[str, ...]  # ``tool`` 是这几个值的归它
    # 校验收到的、文件里读出来的一笔：返回规整后的，不合法返回 None。编号和 models.COMMON 里的字段
    # 由 models.sanitize_stroke 统一校验，这里不管。
    clean: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]
    # 存进文件时，除了每一种都有的（id、tool、color、w、n、dev、p），还写哪几项，照这个顺序
    fields: Tuple[str, ...]
    # 有这种内容的白板写成几版（storage.py）：只认识更早版本的程序会只读打开，不会存坏
    file_version: int


_by_tool: Dict[str, Kind] = {}


def register(kind: Kind) -> None:
    for tool in kind.tools:
        _by_tool[tool] = kind


def registered() -> List[Kind]:
    return list(dict.fromkeys(_by_tool.values()))


def of(stroke: Mapping[str, Any]) -> Kind:
    """这一笔是哪一种。``tool`` 不认识的当成笔迹。"""
    tool = stroke.get("tool")
    return (_by_tool.get(tool) if isinstance(tool, str) else None) or _by_tool["pen"]
