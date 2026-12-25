BUG = "iPad 白板库开着、边栏展开时进分屏，边栏占满窗口，看不到白板（033 待办）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "      if (narrow && !this.narrow && !this.sidebarHidden && !this.folderEdit) this.toggleSidebar();\n"
NEW = ""
TESTS = [
    "tests/e2e/test_library_back.py::test_the_boards_stay_in_sight_when_the_window_narrows",
]
