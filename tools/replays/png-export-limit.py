BUG = "导出 PNG 用了屏幕的时限，慢的页导不出来（测试审校 2026-12-24）"
FILE = "whiteboard/export.py"
OLD = "source, limit=docproc.EXPORT_LIMIT, scale=k)"
NEW = "source, scale=k)"
TESTS = ["tests/test_pdf_process.py::test_an_exported_page_may_take_longer_than_one_on_the_screen"]
