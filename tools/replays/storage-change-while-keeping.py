BUG = "另存别处那份的时候文件又被换掉，后来的那份被盖掉"
FILE = "packages/inksync/inksync/storage.py"
OLD = "                    seen = self._seen[board_id]\n"
NEW = "                    break\n"
TESTS = ["packages/inksync/tests/test_storage_outside.py::test_a_change_that_arrives_while_the_last_one_is_being_kept"]
