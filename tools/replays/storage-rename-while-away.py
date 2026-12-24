BUG = "033 A7：文件不在时给只读的白板改名，显示改成了，文件一回来又变回去"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        if mtime is None:\n            return None  # 文件不在，rewrite_meta 里记过日志\n"
NEW = ""
TESTS = ["packages/inksync/tests/test_outside_while_open.py::test_renaming_a_board_whose_file_is_away_fails"]
