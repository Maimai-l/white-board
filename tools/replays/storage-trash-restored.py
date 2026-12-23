BUG = "读不到又回来的白板，移到回收站再恢复，文件里还记着在回收站，一个月后被彻底删掉"
FILE = "packages/inksync/inksync/storage.py"
OLD = "_Doubt(given, "
NEW = "_Doubt(doubt.meta, "
TESTS = ["tests/test_storage_safety.py::test_a_board_restored_from_the_trash_is_not_deleted_later"]
