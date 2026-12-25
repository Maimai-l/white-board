BUG = "导出一页的时限不是 5 分钟（测试审校 2026-12-24）"
FILE = "whiteboard/docproc.py"
OLD = "EXPORT_LIMIT = 300.0"
NEW = "EXPORT_LIMIT = 30000.0"
TESTS = ["tests/test_pdf_process.py::test_time_limits_are_long_enough_for_real_files"]
