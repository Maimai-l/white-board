BUG = "彻底删除时不看文件是否在别处改过，别处写的一起删掉"
FILE = "packages/inksync/inksync/storage.py"
OLD = "if self._keep_before_delete(board_id, path, meta, expected):"
NEW = "if True:"
TESTS = [
    "packages/inksync/tests/test_storage_outside.py::test_deleting_a_board_that_was_changed_outside_keeps_the_change"
]
