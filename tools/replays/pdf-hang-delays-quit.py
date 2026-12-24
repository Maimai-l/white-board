BUG = "有一页画不完时退出应用，要等到时限才退得掉（修 033 的 B1 时发现；以前一直退不掉）"
FILE = "whiteboard/docproc.py"
OLD = "            self._ending.set()\n"
NEW = ""
TESTS = ["tests/test_pdf_process.py::test_no_process_is_left_behind[busy-SIGINT]"]
