BUG = "文件被换成更早的一份：擦掉的笔画回来，改的名字、底纹退回去"
FILE = "packages/inksync/inksync/storage.py"
OLD = "        if _comes_before(theirs, marks, draft):\n            return OLDER\n"
NEW = ""
TESTS = ["packages/inksync/tests/test_two_computers.py::test_an_old_file_does_not_undo_what_was_done_here"]
