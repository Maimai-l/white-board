#!/usr/bin/env python3
"""界面上会冒出来的东西（菜单、面板、对话框、浮层、单独的页面）是不是都在测试里摆出来检查过。

在源码里找每一处入口，和清单 ``tests/e2e/ui_surfaces.json`` 对一遍（``tests/test_ui_surfaces.py``，
在 ``make fast`` 里跑）：新加了一处、清单里没有，就失败。清单给每个入口记着它摆在哪个状态里
（``look``，test_ui_*.py 里 ``check`` / ``tour`` 的名字，也是截图的文件名）、那时屏幕上看得见什么
（``shows``，选择器）；跑到那个状态时 ui_check.py 会核对它真的在。摆不出来的写 ``why``。

用法::

    python3 tools/ui_surfaces.py    # 每个入口和它摆在哪里，清单里多了、少了什么

认得的入口：

- 界面脚本（``whiteboard/web/static/js/*.js``）里：弹菜单 ``showMenu(``、确认框 ``.confirm(``、
  ``showLocked(``、``showPopover(``、``new XxxDialog(``、面板的种类（``panelContent`` 里的
  ``kind === "…"``）、白板库边栏上的每一处、挂到界面根节点或 ``document.body`` 上的一层、
  写着 ``role: "menu" / "dialog" / "tooltip" / "toolbar"`` 的元素；
- 页面：``whiteboard/web/*.html``，和 Python 里拼出 ``<!doctype html>`` 的函数。

消息条共用一个组件（``message``），只登记组件，不登记每一句话。笔具盘自己的弹层（``pkpicker.js`` 继承
来的那几个）不在这些形状里，test_ui_hard.py 里 ``picker-…`` 那几个状态摆着。换个写法绕过这些形状的入口认不出来，
所以新加一种弹出层时，把它的形状加进 ``SHAPES``。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "whiteboard"
SCREENS = ROOT / "tests" / "e2e"
LIST = SCREENS / "ui_surfaces.json"

# 种类 → 入口的写法。有一个括号的，括住的那段也写进名字
SHAPES = {
    "菜单": r"(?<!function )\bshowMenu\(",
    "确认框": r"\.confirm\(",
    "只读提示": r"\.showLocked\(",
    "弹出框": r"\.showPopover\(",
    "对话框": r"\bnew (\w+)Dialog\(",
    "面板": r"""\bkind === "(\w+)"\) return (?:this\.|\{)""",
    "白板库": r"""\brow\(\{\s*key: ["`](\w+)""",
    "一层": r"""(?:\broot|\bdocument\.body)\)?\.append(?:Child)?\(""",
    "浮层": r"""role: "(menu|dialog|tooltip|toolbar)\"""",
}
COMMENT = re.compile(r"/\*.*?\*/|(?<![:\w\"'`])//[^\n]*", re.S)
# 函数和方法的开头：``  name(…) {``、``function name(``、``const name = (…) =>``
FUNCTION = re.compile(
    r"^(?:export )?(?:async )?function (\w+)\(|^  (?:async |get |static )*(\w+)\([^\n]*\{$|^(?:export )?const (\w+) = (?:async )?\(",
    re.M,
)
PAGE = re.compile(r"<!doctype html", re.I)


def _numbered(found: List[str]) -> List[str]:
    """同一个函数里有几处一样的，后面的加上 #2、#3。"""
    seen: Dict[str, int] = {}
    names = []
    for name in found:
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f"{name} #{seen[name]}")
    return names


def in_script(source: str) -> List[str]:
    """一个界面脚本里的入口，按先后：``函数 种类``。"""
    source = COMMENT.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), source)
    owners = [(match.start(), next(filter(None, match.groups()))) for match in FUNCTION.finditer(source)]
    found: List[Tuple[int, str]] = []
    for kind, shape in SHAPES.items():
        for match in re.finditer(shape, source):
            owner = next((name for start, name in reversed(owners) if start <= match.start()), "")
            found.append((match.start(), " ".join(filter(None, [owner, kind, *match.groups()]))))
    return _numbered([name for _at, name in sorted(found)])


def in_python(source: str) -> List[str]:
    """一个 Python 文件里拼出整页的函数。"""
    owners = [(match.start(), match.group(1)) for match in re.finditer(r"^(?:async )?def (\w+)\(", source, re.M)]
    return sorted(
        {
            next((name for start, name in reversed(owners) if start <= match.start()), "")
            for match in PAGE.finditer(source)
        }
    )


def surfaces(app: Path = APP) -> List[str]:
    """所有入口：``文件：函数 种类``。"""
    found = []
    for path in sorted((app / "web" / "static" / "js").glob("*.js")):
        found += [f"{path.name}：{name}" for name in in_script(path.read_text("utf-8"))]
    found += [f"{path.name}：页面" for path in sorted((app / "web").glob("*.html"))]
    for path in sorted(app.rglob("*.py")):
        found += [f"{path.name}：{name} 页面" for name in in_python(path.read_text("utf-8"))]
    return found


def load() -> Dict[str, Dict[str, str]]:
    return json.loads(LIST.read_text("utf-8"))


def compare(found: List[str], listed: Dict[str, Dict[str, str]]) -> Tuple[List[str], List[str]]:
    """（清单里没有的入口，已经不在了的登记）"""
    return [name for name in found if name not in listed], [name for name in listed if name not in found]


def looks(folder: Path = SCREENS) -> List["re.Pattern[str]"]:
    """测试里摆出来的状态，每个是一条匹配名字的正则（拼名字用的变量那一段匹配任何东西）。"""
    found = set()
    for path in folder.glob("test_ui_*.py"):
        source = path.read_text("utf-8")
        for before, name in re.findall(r"""\b(tour\(|view\(|check\(\w+, )f?"([^"]+)\"""", source):
            pattern = re.sub(r"\\\{.*?\\\}", ".+", re.escape(name))
            found.add(pattern if before.startswith("check") else f".+-{pattern}")
    return [re.compile(pattern) for pattern in sorted(found)]


def unseen(listed: Dict[str, Dict[str, str]], patterns: List["re.Pattern[str]"]) -> List[str]:
    """登记的状态在测试里已经没有了的。"""
    return [
        name
        for name, where in listed.items()
        if "why" not in where and not any(pattern.fullmatch(where["look"]) for pattern in patterns)
    ]


def main() -> int:
    found, listed = surfaces(), load() if LIST.is_file() else {}
    for name in found:
        where = listed.get(name)
        print(f"{name}  →  {'清单里没有' if where is None else where.get('look') or '没摆：' + where['why']}")
    missing, stale = compare(found, listed)
    gone = unseen(listed, looks())
    for title, names in (("清单里没有", missing), ("已经不在了", stale), ("登记的状态不存在", gone)):
        if names:
            print(f"\n{title}：\n  " + "\n  ".join(names))
    return 1 if missing or stale or gone else 0


if __name__ == "__main__":
    sys.exit(main())
