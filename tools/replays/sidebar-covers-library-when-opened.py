BUG = "iPad 全屏时开着边栏，关掉白板库，进分屏再打开，看到的是占满窗口的边栏（查 033 待办时发现）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "    if (this.narrow) this.sidebarHidden = true; // 上次在宽的窗口里开着边栏，这次打开时窄了\n"
NEW = ""
TESTS = [
    "tests/e2e/test_library_back.py::test_the_library_opens_on_the_boards_in_a_window_narrowed_since",
]
