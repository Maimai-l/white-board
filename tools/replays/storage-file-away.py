BUG = "033 A6：文件暂时不在时打开是空板，写一笔就生成只有这一笔的新文件"
FILE = "packages/inksync/inksync/storage.py"
OLD = "if gone is None and (known is None or not self._mtimes.get(board_id)):"
NEW = "if True:"
TESTS = ["tests/test_storage_safety.py::test_a_board_whose_file_is_away_opens_read_only"]
