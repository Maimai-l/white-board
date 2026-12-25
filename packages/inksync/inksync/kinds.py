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
    # 存进文件时，除了每一种都有的（id、tool、color、w、n、dev、p），还写哪几项，照这个顺序；None 是有什么写什么
    fields: Optional[Tuple[str, ...]]
    # 有这种内容的白板写成几版（storage.py）：只认识更早版本的程序会只读打开，不会存坏。
    # None 是比这一版能读的还高一版
    file_version: Optional[int]
    # 垫在下面的（图片）：不管先后，总在没有这一项的那些下面，这几样之间再照先后（页面那边是 ``under``）
    under: bool = False
    # 一定有的几项。1.3.3 和更早的页面不认识这一种，挪一下、撤销清空时发来的没有它们，
    # 服务端照原来的补齐（models.with_needed）
    needs: Tuple[str, ...] = ()

    @property
    def erasable(self) -> bool:
        """像素橡皮擦得掉：擦掉的几块记在 ``m`` 里（页面那边是登记了 ``erase``）。"""
        return self.fields is not None and "m" in self.fields


# 登记在这个 ``tool`` 下的接住别的种类都不认的：以后的版本写的（models.py 的 UNKNOWN）
ANY = "*"

_by_tool: Dict[str, Kind] = {}


def register(kind: Kind) -> None:
    for tool in kind.tools:
        _by_tool[tool] = kind


def registered() -> List[Kind]:
    return list(dict.fromkeys(_by_tool.values()))


def of(stroke: Mapping[str, Any]) -> Kind:
    tool = stroke.get("tool")
    return (_by_tool.get(tool) if isinstance(tool, str) else None) or _by_tool[ANY]
