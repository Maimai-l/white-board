BUG = "很久以前打开过一次白板的设备，永远能往里写（033 的 A2）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        return self._signed(board_id, epoch) and self._epoch_age(epoch) < EPOCH_TTL\n"
NEW = "        return self._signed(board_id, epoch)\n"
TESTS = ["tests/test_late_ink.py::test_proof_expires_after_thirty_days"]
