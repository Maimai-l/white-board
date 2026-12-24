BUG = "大幅图纸量过字号以后，画得慢的页看不了，PNG 和写了字的 PDF 导不出（033 的 B1 的修法带来的，审查发现）"
FILE = "whiteboard/docproc.py"
OLD = '                if remember and (exc.why in ("crash", "memory") or (exc.why == "timeout" and screen)):\n'
NEW = "                if path is not None:\n"
TESTS = ["tests/test_pdf_process.py::test_measuring_text_slowly_costs_the_pages_nothing"]
