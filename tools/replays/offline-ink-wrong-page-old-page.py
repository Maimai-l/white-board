BUG = "同上，页面是旧版本、自己不会换算：由服务端挪（033 的 A23）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        if epoch != runtime.epoch and self._signed(board_id, epoch):\n"
NEW = "        if False:\n"
TESTS = ["tests/fault/test_pages_moved_offline.py::test_every_way_of_writing_follows_the_page"]
