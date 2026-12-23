BUG = "033 A5：文件不在时移进回收站，文件原样回来，清空回收站后多出一块「在别处改过的版本」"
FILE = "packages/inksync/inksync/storage.py"
OLD = "(self._filed.pop(board_id, meta), "
NEW = "(meta, "
TESTS = ["tests/test_storage_safety.py::test_a_board_trashed_while_its_file_was_away_leaves_nothing_behind"]
