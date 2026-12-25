BUG = "连上时收到新白板，收尾的删除抢在攒着的打字前面发，删掉的字框又出来（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "!this._loading && !this._handling && "
NEW = "!this._loading && "
TESTS = ["tests/e2e/test_reconnect.py::test_a_box_emptied_right_before_the_board_changes_stays_gone"]
