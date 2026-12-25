BUG = "重连之后，旧连接里攒着的几步才到，盖掉了别人后来写的"
FILE = "packages/inksync/inksync/hub.py"
# 两道都撤掉才放得过去：做过的不再做，旧连接上的不做
OLD = "        if self._seen(conn, runtime, cid):\n"
NEW = "        self._claimed.clear()\n        if False:\n"
TESTS = ["tests/e2e/test_offline_text.py::test_an_old_connection_delivering_late_does_not_overwrite_newer_words"]
