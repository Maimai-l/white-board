BUG = "Mac 导出对话框开着时按 ⌘Z，撤销的是后面白板上看不见的笔迹（025 第四步）"
FILE = "whiteboard/web/static/js/ui-export.js"
OLD = "        if (this.desk) event.stopPropagation();\n"
NEW = ""
TESTS = ["tests/e2e/test_mac_export.py::test_shortcuts_do_not_reach_the_board_behind_the_dialog"]
