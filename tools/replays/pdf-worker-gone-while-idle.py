BUG = "读 PDF 的子进程闲着时没了，下一份好的 PDF 导不进来，普通白板导不出 PNG（033 的 B1 的修法带来的，审查发现）"
FILE = "whiteboard/docproc.py"
OLD = '        if not self.taken and why != "cancelled":\n'
NEW = "        if False:\n"
TESTS = [
    "tests/test_pdf_process.py::test_a_pdf_still_opens_after_the_idle_process_was_killed",
    "tests/test_pdf_process.py::test_a_process_that_only_ever_refused_retires_too",
]
