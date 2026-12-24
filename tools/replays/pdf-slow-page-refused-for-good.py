BUG = "有一次画得太慢的页，之后一直说可能已损坏，不再画（033 的 B1 的修法带来的，审查发现）"
FILE = "whiteboard/docproc.py"
OLD = '        return time.monotonic() < self.until if self.why == "timeout" else self.count >= MAX_FAILURES\n'
NEW = "        return True\n"
TESTS = ["tests/test_pdf_process.py::test_a_page_that_took_too_long_is_tried_again_later"]
