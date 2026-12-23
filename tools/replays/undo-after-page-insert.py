BUG = "文档板插入一页后还能撤销，笔画落在挪动之前的位置（033 的 A26）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "msg.epoch !== this.boardEpoch\n"
NEW = "msg.epoch !== this.net.epoch\n"
TESTS = ["tests/e2e/test_refresh.py::test_undo_is_cleared_when_a_page_is_inserted"]
