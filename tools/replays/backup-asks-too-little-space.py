BUG = "033 A15 复核：提示的「需要 X 可用空间」没有按簇取整，照着腾出来以后还是备份不了"
FILE = "whiteboard/backup.py"
OLD = "    return math.ceil(size / cluster) * cluster\n"
NEW = "    return size\n"
TESTS = ["tests/test_backup.py::test_the_space_asked_for_the_boards_is_enough"]
