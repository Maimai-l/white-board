BUG = "033 A6：只读地开着，文件回来了还是只读，要换到别的白板再换回来"
FILE = "packages/inksync/inksync/hub.py"
OLD = "                    await self._reread(board_id, runtime)\n"
NEW = "                    pass\n"
TESTS = ["packages/inksync/tests/test_outside_while_open.py::test_a_locked_board_opens_when_its_file_is_back"]
