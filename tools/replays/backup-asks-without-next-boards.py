BUG = "033 A15 复核：提示原件要多少空间时，没算下一次要先备份的白板，照着腾出来以后还是没带原件"
FILE = "whiteboard/backup.py"
OLD = "        self._leave = RESERVE + (0 if self.shares else coming * self._full_size)\n"
NEW = "        self._leave = RESERVE + (0 if self.shares else self._full_size)\n"
TESTS = ["tests/test_backup.py::test_the_space_asked_for_the_originals_is_enough"]
