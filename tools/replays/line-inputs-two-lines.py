BUG = "一条线写满多出一个词，马上写另一条线，后写的字被推到了下一条（024）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (session.several) this.settleOthers();"
NEW = ""
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_two_lines_written_before_the_words_move"]
