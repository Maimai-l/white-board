"""盖在白板上的几层由 ``whiteboard/web/static/js/overlays.js`` 管（034 的 9.3）：别的文件不许再自己在 window 上听。

它自己怎么算在 ``tests/js/overlays.test.mjs``，页面上看得到的在 ``tests/e2e/test_overlays.py``。
"""

from __future__ import annotations

from test_tools_state import places

# 还没接进来的（034 的 9.4），只减不增
WAITING = {
    "app.js": 2,  # 白板的快捷键（一直在）；只读查看应用白板
    "ui-boards.js": 3,  # 白板库，新建白板的两种面板
    "ui-export.js": 1,
    "ui-import.js": 1,
}


def test_only_the_stack_listens_for_keys():
    found = [name for name, line in places(r'(?<![.\w])addEventListener\("keydown"')]
    assert {name: found.count(name) for name in found} == {"overlays.js": 1, **WAITING}


def test_the_layers_on_the_stack_do_not_watch_for_clicks_outside():
    files = {name for name, _ in places(r'(?<![.\w])addEventListener\(\s*"pointerdown"')}
    assert not files & {"ui-menu.js", "ui-dialogs.js", "ui-settings.js", "ui.js", "ui-feedback.js"}
