BUG = "每条线一个输入框，行首退格接不到上一行（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = "if (this.wide || focus !== stop) this.host.remove"
NEW = "if (this.wide) this.host.remove"
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_backspace_at_the_start_joins_the_line_above"]
