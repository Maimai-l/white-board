"""手里的工具只有一份（``whiteboard/web/static/js/tools-state.js``，033 的 C1）：别的文件不许另存、另写。

它自己怎么算在 ``tests/js/tools-state.test.mjs``，页面上看得到的在 ``tests/e2e/test_tool_state.py``。
"""

from __future__ import annotations

import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "whiteboard" / "web" / "static" / "js"


def places(pattern):
    """``pattern`` 出现在哪些文件的哪几行（注释不算）。"""
    found = []
    for path in sorted(JS.glob("*.js")):
        code = re.sub(r"/\*.*?\*/", "", path.read_text("utf-8"), flags=re.S)
        for line in code.splitlines():
            if re.search(pattern, re.sub(r"(?<!:)//.*", "", line)):
                found.append((path.name, line.strip()))
    return found


def test_only_the_store_keeps_the_tool_on_this_device():
    assert {name for name, _ in places(r"whiteboard\.(tool|textTool)\b['\"]")} == {"tools-state.js"}


def test_the_pad_gets_its_tool_from_one_place():
    """手写板的 tool 由 app.js 推过去；录像回放时换成录像里的，放完推回来。"""
    writes = places(r"\b(this|app|ui|pad|window\.whiteboard)\.tool = |\.setTool\(")
    assert {name for name, _ in writes} == {"app.js", "recorder.js", "pkpicker.js"}
    assert [line for name, line in writes if name == "app.js"] == [
        "this.tool = this.ui.tools.forPad();",
        "this.setTool(tools.forPad());",
    ]
    assert [line for name, line in writes if name == "pkpicker.js"] == ["super.setTool(tool);"]  # 那份实现自己的
