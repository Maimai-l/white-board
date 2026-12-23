BUG = "文件不在时点「仍然编辑」，解锁成一块空板，写出只有新笔画的文件"
FILE = "packages/inksync/inksync/storage.py"
OLD = "if doubt is not None and doubt.stamp is None:"
NEW = "if False:"
TESTS = ["packages/inksync/tests/test_storage_outside.py::test_a_board_whose_content_was_never_read_cannot_be_unlocked"]
