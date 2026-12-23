BUG = "写到一半换了白板，系统又打断了这一笔，后半截画到新白板上"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    this.input.forget();\n"
NEW = ""
TESTS = ["tests/e2e/test_lost_ink.py::test_a_stroke_the_system_interrupted_does_not_continue_on_the_next_board"]
