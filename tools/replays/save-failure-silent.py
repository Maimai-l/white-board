BUG = "Mac 磁盘满、写不进去时只记日志，设备上看不出来，退出就丢了（033 的 A8）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        self._unsaved[board_id] = reason\n"
NEW = ""
TESTS = ["tests/e2e/test_not_saved.py::test_every_device_says_so_until_the_strokes_are_saved"]
