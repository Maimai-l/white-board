BUG = "缩放菜单写着「实际大小 ⌘0」，按 ⌘0 却把内容铺满窗口（2026-12-23 核对文档时发现）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "      this.actualSize(); // 和缩放菜单里「实际大小 ⌘0」一样\n"
NEW = "      this.fit();\n      this.syncZoom();\n"
TESTS = [
    "tests/e2e/test_mac_bar.py::test_command_0_is_actual_size_as_the_zoom_menu_says",
]
