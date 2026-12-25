BUG = "一页画不完，同一份 PDF 的别的页都要等到它超时（033 的 B1）"
FILE = "whiteboard/docproc.py"
OLD = "MAX_PER_FILE = 2\n"
NEW = "MAX_PER_FILE = 1\n"
TESTS = ["tests/test_pdf_process.py::test_a_page_that_hangs_does_not_hold_up_the_other_pages"]
