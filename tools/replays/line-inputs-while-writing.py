BUG = "随手写写满一行时，正在写的输入框被改了内容，系统会丢字（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = "this.pending = this.writing && !this.inPlace();"
NEW = "this.pending = false;"
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_the_input_is_left_alone_while_the_pencil_writes"]
