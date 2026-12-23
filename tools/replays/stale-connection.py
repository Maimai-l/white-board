BUG = "客户端已经换了连接，旧连接里的几步先到了，又在新连接上重发一遍"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        if self._stale(conn, cid):\n"
NEW = "        if False:\n"
TESTS = ["packages/inksync/tests/test_textmerge.py::test_an_old_connection_cannot_undo_what_came_after"]
