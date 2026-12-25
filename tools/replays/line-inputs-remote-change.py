BUG = "笔正在写时合进来别的设备的改动，正在写的输入框被动了（024）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "return this.composing || this.editor.writing;"
NEW = "return this.composing;"
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_a_change_from_elsewhere_waits_for_the_pencil"]
