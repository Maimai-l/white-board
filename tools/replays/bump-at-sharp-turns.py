BUG = "笔往回折的地方有一个疙瘩（039，用户 2026-12-24：「笔写出来的字迹会出现”毛刺“」）"
FILE = "packages/inksync/inksync/web/vendor/perfect-freehand.js"
OLD = "        mulInto(_offset, _offset, 1 / (len(_offset) || 1));\n"
NEW = ""
TESTS = ["tests/e2e/test_brushes.py::test_sharp_turns_leave_no_bump"]
