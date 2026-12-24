BUG = "正写着时别的设备换了白板又写了一笔，抬笔处理时出错，那一笔刷新后还是看不到"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "        this.net.astray = true; // 序号已经过了这一条，下次连上取整块，和 net._deliver 一样\n"
NEW = ""
TESTS = ["tests/e2e/test_offline_state.py::test_a_stroke_lost_while_the_pen_was_down_is_there_after_a_refresh"]
