BUG = "断线期间 Mac 上的应用重开过，断线时写的字照样被拒收（033 的 A2）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        return self._signed(board_id, epoch) and self._epoch_age(epoch) < EPOCH_TTL\n"
NEW = "        return False\n"
TESTS = ["tests/e2e/test_lost_ink.py::test_ink_written_offline_survives_a_restart_of_the_mac_app"]
