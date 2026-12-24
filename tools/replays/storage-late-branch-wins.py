BUG = "这边插入的页，被另一台断网时写的旧分支换掉，退出后就没了"
FILE = "packages/inksync/inksync/storage.py"
OLD = "        return APART\n"
NEW = "        return NEWER\n"
TESTS = [
    "packages/inksync/tests/test_two_computers.py::test_an_old_branch_arriving_late_does_not_replace_what_was_done_here",
    "tests/test_storage_safety.py::test_blank_pages_inserted_on_either_computer_are_kept",
]
