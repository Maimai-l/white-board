BUG = "写到一半换到打开过的另一题：这一笔落到那一题上，或者要等笔抬起来才换"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    // 手上这一笔、正在编辑的字算原来那块的\n    this.input.settle();\n"
NEW = ""
TESTS = ["tests/e2e/test_embed.py::test_switching_questions_in_the_middle_of_a_stroke_keeps_it_on_its_own"]
