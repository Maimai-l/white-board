BUG = "文字框边框额外卡了一行，无法伸缩（12-13）"
FILE = "whiteboard/web/static/js/text-editor.js"
OLD = "if (!placeholder && last && last.nodeType === 3"
NEW = "if (false && last.nodeType === 3"
TESTS = ["tests/e2e/test_text.py::test_a_line_break_at_the_end_adds_one_line_not_two"]
