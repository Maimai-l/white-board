BUG = "刚擦掉、还没到下一帧，重取的整块到了，擦掉的又出来（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "      if (this.eraseFlush) this.flushErase();\n      // iPad App：离开的这块"
NEW = "      // iPad App：离开的这块"
TESTS = ["tests/e2e/test_reconnect.py::test_ink_erased_in_this_frame_does_not_come_back"]
