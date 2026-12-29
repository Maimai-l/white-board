BUG = "导出失败时什么都不说（1.3.1 审查）"
FILE = "whiteboard/web/static/js/ui-export.js"
OLD = '      this.ui.message(err.status === 404 ? "连接 Mac 后可导出" : "导出失败", "close", 6000);\n'
NEW = ""
TESTS = ["tests/e2e/test_export_dialog.py::test_an_export_that_fails_says_so_and_can_be_tried_again"]
