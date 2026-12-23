BUG = "033 A5：白板开着时文件被同步盘或恢复备份改了，下次保存直接盖掉"
FILE = "packages/inksync/inksync/storage.py"
OLD = "                self._keep_outside_change(board_id, path, blob, based_on or self._seen.get(board_id))\n"
NEW = ""
TESTS = ["tests/test_storage_safety.py::test_a_board_changed_by_another_program_while_open_keeps_both"]
