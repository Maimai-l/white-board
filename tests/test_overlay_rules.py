"""盖在白板上的几层由 ``whiteboard/web/static/js/overlays.js`` 管（034 的 9.3、9.4）：别的文件不许再自己在 window 上听。

它自己怎么算在 ``tests/js/overlays.test.mjs``，页面上看得到的在 ``tests/e2e/test_overlays.py``。
"""

from __future__ import annotations

import re

from test_tools_state import JS, places


def test_only_the_stack_listens_for_keys():
    """另一处是 app.js 的 bindKeys：白板自己的快捷键，有任何一层开着时都不收。"""
    found = [name for name, line in places(r'(?<![.\w])addEventListener\("keydown"')]
    assert {name: found.count(name) for name in found} == {"overlays.js": 1, "app.js": 1}


def test_the_layers_on_the_stack_do_not_watch_for_clicks_outside():
    pattern = r'(?<![.\w])(?:addEventListener\(\s*|this\._on\(\s*window,\s*)"pointerdown"'
    files = {path.name for path in JS.glob("*.js") if re.search(pattern, path.read_text("utf-8"))}
    # app.js：手指在白板上长按；text-tool.js：在白板上点选文字框；ui-common.js：吞掉松手补出来的 click
    assert files == {"overlays.js", "app.js", "text-tool.js", "ui-common.js"}


def test_no_layer_asks_what_else_is_open():
    found = {name for name, _ in places(r"\boverlayOpen\(") if name != "overlays.js"}
    # 白板的快捷键；跨过午夜重画白板库时菜单开着就先不画；iPad 请求配对时开着对话框就不弹面板
    assert found == {"app.js", "ui-boards.js", "ui-pairing.js"}
