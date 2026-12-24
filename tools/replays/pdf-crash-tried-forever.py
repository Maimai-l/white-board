BUG = "画一次崩一次的那一页，每次翻到都再试一遍（033 的 B1）"
FILE = "whiteboard/docproc.py"
OLD = "                    if failure.holds(scale):\n"
NEW = "                    if False:\n"
TESTS = ["tests/test_pdf_process.py::test_a_page_that_keeps_crashing_is_not_tried_again"]
