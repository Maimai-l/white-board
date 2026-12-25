BUG = "出过一次错之后，每次重连都重取整块（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "      if (msg.strokes) this.astray = false; // 整块到了，不只是要过\n"
NEW = ""
TESTS = ["tests/e2e/test_reconnect.py::test_after_a_fault_only_one_reconnect_fetches_the_whole_board"]
