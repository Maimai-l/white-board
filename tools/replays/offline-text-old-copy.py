BUG = "重连之后，旧连接里攒着的几步才到，盖掉了别人后来写的"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        return isinstance(cid, str) and cid in self._applied and cid not in conn.sent\n"
NEW = "        return False\n"
TESTS = ["tests/e2e/test_offline_text.py::test_an_old_connection_delivering_late_does_not_overwrite_newer_words"]
