BUG = "033 A5：文件不在时改了元数据，文件原样回来，彻底删除后多出一块「在别处改过的版本」"
FILE = "packages/inksync/inksync/storage.py"
OLD = "(self._filed.pop(board_id, meta), "
NEW = "(meta, "
TESTS = [
    "packages/inksync/tests/test_storage_outside.py::test_a_change_never_written_to_the_file_is_not_taken_for_someone_elses"
]
