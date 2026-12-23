BUG = "白板载入到一半时改名，名字退回旧的，还多出一份「在别处改过的版本」"
FILE = "packages/inksync/inksync/storage.py"
OLD = "            if not fresh and not last:\n                return False\n"
NEW = ""
TESTS = [
    "packages/inksync/tests/test_storage_outside.py::test_a_board_renamed_while_it_is_being_read_keeps_the_new_name"
]
