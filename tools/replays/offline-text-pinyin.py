BUG = "正在选拼音时连上了，编辑器里的字被合并进来的换掉，拼音断了"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (!now || this.composing || sameBox(session.base, now)) return;"
NEW = "if (!now || sameBox(session.base, now)) return;"
TESTS = ["tests/e2e/test_offline_text.py::test_the_word_being_composed_is_left_alone"]
