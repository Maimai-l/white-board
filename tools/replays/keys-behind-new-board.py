BUG = "新建白板的面板开着时按 ⌘⌫、回车，删掉、打开的是后面白板库里选中的那块（034 的 9.4）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "    state.uncover = openOverlay({\n"
NEW = "    state.uncover = (() => () => {})({\n"
TESTS = [
    "tests/e2e/test_keys_behind.py::test_the_new_board_panel_keeps_the_keys_from_the_library_behind_it",
]
