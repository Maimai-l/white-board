BUG = "033 A5：已经存好的白板，文件被换成旧的一份，退出后笔迹就没了"
FILE = "packages/inksync/inksync/hub.py"
OLD = "            replaced = outside not in (None, AWAY, runtime.accepted)\n"
NEW = "            replaced = False\n"
TESTS = ["packages/inksync/tests/test_outside_while_open.py::test_what_is_only_in_memory_is_written_back"]
