BUG = "033 A5：开着、已经存好的白板，文件被换成旧的一份，屏幕上的笔迹只剩内存里有，没有写回去"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        elif order == NEWER:\n"
NEW = "        elif order != APART:\n"
TESTS = ["packages/inksync/tests/test_outside_while_open.py::test_what_is_only_in_memory_is_written_back"]
