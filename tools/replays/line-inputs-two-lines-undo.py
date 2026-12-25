BUG = "停笔以前写了两条线，撤销一次两条都没了（024）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "this.remember(edit, true);"
NEW = ""
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_two_lines_written_before_the_words_move"]
