BUG = "存好后文件被旧的换掉，释放白板时把内存里的内容也丢了（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "(not runtime.dirty and self.storage.look(board_id) in (None, runtime.accepted))"
NEW = "not runtime.dirty"
TESTS = ["packages/inksync/tests/test_outside_while_open.py::test_a_board_whose_file_was_swapped_is_not_forgotten"]
