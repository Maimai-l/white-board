BUG = "两台电脑共享白板：认不出另一台是接着这份改的，它擦掉、插页之后这边多出一块"
FILE = "packages/inksync/inksync/storage.py"
OLD = "            if (ours and ours[-1] in marks) or not followed.isdisjoint(marks):\n"
NEW = "            if False:\n"
TESTS = [
    "packages/inksync/tests/test_two_computers.py::test_what_the_other_computer_did_is_not_undone",
    "packages/inksync/tests/test_two_computers.py::test_the_other_computer_is_recognised_however_it_went_on",
]
