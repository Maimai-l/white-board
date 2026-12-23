BUG = "033 C8：写盘写到一半被杀，留下的临时文件没有人清"
FILE = "packages/inksync/inksync/storage.py"
OLD = "            tempfiles.clear(self.boards_dir)\n            tempfiles.clear(self.root)\n"
NEW = ""
TESTS = ["tests/fault/test_power_cut.py::test_a_write_cut_short_leaves_nothing_behind"]
