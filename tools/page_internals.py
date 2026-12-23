#!/usr/bin/env python3
"""端到端测试里还有几处直接读页面的内部对象（``whiteboard.state``、``whiteboard.ui`` 这些）。

测试要读内部状态，走 ``tests/e2e/probe.js``（页面里的 ``window.__t``）：那里按用意起名，应用内部
怎么改，只改那一个文件（docs/backlog/034-decoupling.md 第 8 条）。还没改过来的按文件记在
``tests/e2e/page_internals.json`` 里，``tests/test_page_internals.py`` 在 ``make fast`` 里核对：
多一处就失败；少了要把清单同步改小。

用法::

    python3 tools/page_internals.py                    # 每个文件几处，和清单差多少
    python3 tools/page_internals.py test_picker.py     # 这个文件里是哪几行
    python3 tools/page_internals.py --write            # 按现在的数重写清单（去掉几处之后用）

数的是跑在页面里的代码：Python 文件里的字符串（``page.evaluate``、``wait_for_function``、拼出来的
f-string），和 probe.js 以外的 .js 文件。不数的：``from whiteboard import …`` 这些 Python 代码、
注释和 docstring、``whiteboard/app.py`` 这样的路径、``'whiteboard.tool'`` 这样的 localStorage 键、
外壳的接口 ``whiteboardShell`` 和 ``messageHandlers.whiteboard``。
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "tests" / "e2e"
BASELINE = "page_internals.json"
PROBE = "probe.js"  # 唯一可以碰内部对象的文件

# 名字叫 whiteboard 的那个对象：whiteboard.x、window.whiteboard、whiteboard[…]、= whiteboard;、window['whiteboard']。
# 前面紧挨着引号的是字符串（localStorage 的键），紧挨着一个点的是别的对象的字段（window 的除外；
# 三个点是展开，算引用），
# 后面是 / 或 - 的是路径和文件名，是冒号的是对象的键
REFERENCE = re.compile(
    r"""(?<![\w$/'"`-])(?<!(?<!\.\.)\.)(?:(?:window|self|globalThis)\s*\??\.\s*)?whiteboard(?![\w$/:-])"""
    r"""|(?<=\[)\s*(['"`])whiteboard\1\s*(?=\])"""
)
# 注释里提到的不算；http:// 的两条斜线不是注释
JS_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\w])//[^\n]*", re.S)
# 整个字符串就是一个 Python 模块名：monkeypatch.setattr("whiteboard.netinfo.x", …)
PYTHON_MODULES = {path.stem for path in (ROOT / "whiteboard").glob("*.py")} | {"routes"}


def in_script(code: str) -> List[int]:
    """``code`` 这段页面脚本里，每一处引用在第几行（从 0 起）。"""
    code = JS_COMMENT.sub(lambda match: "\n" * match.group().count("\n"), code)
    return [code.count("\n", 0, match.start()) for match in REFERENCE.finditer(code)]


def _is_module_name(text: str) -> bool:
    head, *rest = text.split(".")
    return (
        head == "whiteboard" and all(part.isidentifier() for part in rest) and (not rest or rest[0] in PYTHON_MODULES)
    )


def in_python(source: str) -> List[int]:
    """一个 Python 文件的字符串里，每一处引用在第几行（从 1 起；多行的字符串按它里面的行算）。"""
    tree = ast.parse(source)
    prose = {
        id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str) or id(node) in prose:
            continue
        if not _is_module_name(node.value):
            lines += [min(node.lineno + line, node.end_lineno or node.lineno) for line in in_script(node.value)]
    return sorted(lines)


def references(path: Path) -> List[int]:
    text = path.read_text("utf-8")
    return in_python(text) if path.suffix == ".py" else [line + 1 for line in in_script(text)]


def count(folder: Path = FOLDER) -> Dict[str, int]:
    """``folder`` 里每个文件几处，按文件名排；一处都没有的不列。"""
    files = sorted([*folder.glob("*.py"), *folder.glob("*.js")])
    found = {path.name: len(references(path)) for path in files if path.name != PROBE}
    return {name: number for name, number in found.items() if number}


def compare(found: Dict[str, int], allowed: Dict[str, int]) -> Tuple[Dict[str, int], Dict[str, int]]:
    """比清单多的、比清单少的：``{文件: 现在的数}``。"""
    names = sorted(set(found) | set(allowed))
    more = {name: found.get(name, 0) for name in names if found.get(name, 0) > allowed.get(name, 0)}
    fewer = {name: found.get(name, 0) for name in names if found.get(name, 0) < allowed.get(name, 0)}
    return more, fewer


def load(folder: Path = FOLDER) -> Dict[str, int]:
    """清单：``folder`` 里每个文件最多几处。"""
    return json.loads((folder / BASELINE).read_text("utf-8"))


def main(argv: List[str], folder: Path = FOLDER) -> int:
    if argv and argv[0] != "--write":
        for name in argv:
            path = folder / Path(name).name
            lines = path.read_text("utf-8").splitlines()
            for line in references(path):
                print(f"{path.name}:{line}: {lines[line - 1].strip()}")
        return 0
    found, allowed = count(folder), load(folder)
    if argv:
        (folder / BASELINE).write_text(json.dumps(found, indent=2) + "\n", "utf-8")
    for name in sorted(set(found) | set(allowed)):
        now, before = found.get(name, 0), allowed.get(name, 0)
        print(f"{now:5} {name}" + (f"（清单上是 {before}）" if now != before else ""))
    print(f"{sum(found.values()):5} 合计")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
