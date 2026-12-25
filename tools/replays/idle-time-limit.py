BUG = "子进程闲 10 分钟退出，数写错了（测试审校 2026-12-24）"
FILE = "whiteboard/docproc.py"
OLD = "IDLE_SECONDS = 600"
NEW = "IDLE_SECONDS = 600000"
TESTS = ["tests/test_pdf_process.py::test_time_limits_are_long_enough_for_real_files"]
