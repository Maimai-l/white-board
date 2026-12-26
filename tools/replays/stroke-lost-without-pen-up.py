BUG = "笔抬起的信号丢了，再落笔时前一笔直接消失（033 的 C3）"
FILE = "packages/inksync/inksync/web/input.js"
OLD = '    if (role === "draw") this.finishLost(event);\n'
NEW = ""
TESTS = ["tests/e2e/test_small_lost_things.py::test_a_stroke_whose_pen_up_never_came_is_kept"]
