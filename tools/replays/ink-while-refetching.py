BUG = "重取整块的那一瞬间写的字，没记照着哪一版写的，页挪了它不跟着挪（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "board, epoch: this.boardEpoch, transient"
NEW = "board, epoch: this.net.epoch, transient"
TESTS = ["tests/e2e/test_reconnect.py::test_ink_written_while_the_board_is_fetched_again_stays_on_its_page"]
