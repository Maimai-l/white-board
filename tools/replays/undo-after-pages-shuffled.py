BUG = "断线期间页挪过、版面看着没变，撤销把字放回错的一页（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "\n        || layoutIn(msg.epoch) !== layoutIn(this.boardEpoch));"
NEW = ");"
TESTS = ["tests/e2e/test_reconnect.py::test_undo_is_cleared_when_pages_moved_but_the_board_looks_the_same"]
