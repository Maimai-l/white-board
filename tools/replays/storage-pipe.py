BUG = "033：boards/ 里有名字像白板的管道，启动时一直等"
FILE = "packages/inksync/inksync/storage.py"
OLD = "    if not S_ISREG(stat.st_mode):\n        raise "
NEW = "    if False:\n        raise "
TESTS = ["packages/inksync/tests/test_storage_outside.py::test_a_pipe_among_the_boards_does_not_hold_up_anything"]
