BUG = "换题时读本机缓存的那一下落的笔，跑到下一题（033 的 A25）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    await this.lifted();\n"
NEW = ""
TESTS = ["tests/e2e/test_refresh.py::test_ink_started_while_the_next_question_loads_stays_on_the_old_one"]
