BUG = "白板释放后文件换成旧版，重连时说没存下的一笔收过，那一笔没了"
FILE = "packages/inksync/inksync/hub.py"
OLD = "            if self._has(runtime, cid) or (board_id in others and self._has(others[board_id], cid)):\n"
NEW = "            if cid in runtime.cids or cid in self._applied:\n"
TESTS = ["packages/inksync/tests/test_remembered_ops.py::test_a_page_is_told_the_same_as_when_it_sends_again"]
