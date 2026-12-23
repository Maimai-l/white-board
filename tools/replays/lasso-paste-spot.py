BUG = "⌘V 不贴在指针处，贴到屏幕中间（审校 029 第 4 项）"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = "this.pasteAt(this.mouseAt ? this.toWorld(...this.mouseAt) : this.app.viewCenter(), false);"
NEW = "this.pasteAt(this.app.viewCenter(), false);"
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_command_v_pastes_under_the_pointer"]
