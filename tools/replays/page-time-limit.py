BUG = "屏幕上一页的时限不是 90 秒（测试审校 2026-12-24）"
FILE = "whiteboard/docproc.py"
OLD = "LIMIT = 90.0"
NEW = "LIMIT = 9000.0"
TESTS = ["tests/test_pdf_process.py::test_time_limits_are_long_enough_for_real_files"]
