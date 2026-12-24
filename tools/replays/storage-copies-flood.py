BUG = "两个程序轮流写同一块白板，每存一次多出一块「在别处改过的版本」"
FILE = "packages/inksync/inksync/storage.py"
OLD = "if digest is not None and self._add_to_kept(board_id, digest, payload, ours):"
NEW = "if False:"
TESTS = [
    "packages/inksync/tests/test_storage_outside.py::test_two_programs_writing_the_same_board_do_not_flood_the_library"
]
