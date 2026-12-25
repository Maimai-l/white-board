BUG = "iPad 上一排横线只有一个输入框，随手写把字送进了上一行（024，用户 2026-12-24 试用）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "this.lines && stroke.lh ? this.lines : this.box"
NEW = "this.box"
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_each_line_has_its_own_input"]
