BUG = "只用 net.js 的宿主在重取整块时写的，没记照着哪一版写的（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    return this.epoch || (this._given && this._given.board === board ? this._given.epoch : null);"
NEW = "    return this.epoch;"
TESTS = ["tests/fault/test_page_sessions.py::test_ink_sent_while_the_board_is_fetched_again_goes_with_its_page"]
