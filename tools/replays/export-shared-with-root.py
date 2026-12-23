BUG = "打开文件时的动作和页上的链接是同一个对象时，只导出几页会失败，图片、附件会不见（033 的 B14 复核）"
FILE = "whiteboard/pdfpages.py"
OLD = "        for key in _ONLY_IN_ROOT:\n"
NEW = "        for key in root:\n"
TESTS = ["tests/test_export_references.py::test_what_the_page_shares_with_the_root_comes_along"]
