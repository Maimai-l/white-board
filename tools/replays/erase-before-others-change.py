BUG = "刚擦掉、还没到下一帧，别人对这一笔的改动到了，擦掉的又出来（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    if (!mine && this.eraseFlush) this.flushErase();\n"
NEW = ""
TESTS = [
    "tests/e2e/test_reconnect.py::test_ink_erased_in_this_frame_does_not_come_back",
    "tests/e2e/test_reconnect.py::test_a_bite_taken_in_this_frame_stays_when_someone_else_bites_elsewhere",
]
