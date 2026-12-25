BUG = "删掉一行以后，这一排最后一条空线上没有输入框，写不进去（024）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "        this.padRows();\n"
NEW = ""
TESTS = [
    "tests/e2e/test_text_on_lines_tablet.py::test_words_move_down_and_back_up",
    "tests/e2e/test_text_on_lines_tablet.py::test_backspace_at_the_start_joins_the_line_above",
]
