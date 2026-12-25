BUG = "全选之后用输入法打字，拼音出现在下面的空线上（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = "if (focus < from || focus > to) index ="
NEW = "if (false) index ="
TESTS = ["tests/e2e/test_text_on_lines.py::test_pinyin_over_the_empty_rules_too[tablet]"]
