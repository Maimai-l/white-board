BUG = "导出对话框开着时按 ⌘Z，撤销的是后面白板上看不见的笔迹：Mac（025 第四步），接键盘的 iPad（033 的 C2）"
FILE = "whiteboard/web/static/js/ui-export.js"
OLD = '    this.uncover = openOverlay({ kind: "dialog", node: this.scrim, onEscape: () => this.close() });\n'
NEW = "    this.uncover = () => {};\n"
TESTS = [
    "tests/e2e/test_mac_export.py::test_shortcuts_do_not_reach_the_board_behind_the_dialog",
    "tests/e2e/test_overlays.py::test_keys_stay_in_the_layer_on_top",
]
