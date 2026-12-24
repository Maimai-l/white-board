BUG = "1942 字节的 PDF 吃光整台机器的内存（033 的 B1）"
FILE = "whiteboard/docproc.py"
OLD = "                if used > MAX_MEMORY:\n"
NEW = "                if False:\n"
TESTS = ["tests/test_pdf_process.py::test_a_pdf_that_eats_all_memory_is_only_refused"]
