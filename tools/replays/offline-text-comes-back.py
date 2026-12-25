BUG = "新建文字框的回执没到就断线，期间框被删掉，重连后又回来了"
FILE = "packages/inksync/inksync/hub.py"
OLD = '        self._note(self._applied, cid, runtime.meta["id"])\n        self._note(runtime.cids, cid)\n'
NEW = "        pass\n"
TESTS = ["tests/e2e/test_offline_text.py::test_a_deleted_box_does_not_come_back_when_its_receipt_was_lost"]
