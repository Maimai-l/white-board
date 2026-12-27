BUG = "插页、删页之后不马上存，断电就没了（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        if board_id not in self._transient:\n            self.storage.put_meta(runtime.meta)\n            self._save_soon(board_id, runtime)\n"
NEW = "        if board_id not in self._transient:\n            self.storage.put_meta(runtime.meta)\n"
TESTS = ["tests/contract/test_kernel_contract.py::test_a_board_replaced_whole_is_on_the_disk_without_waiting"]
