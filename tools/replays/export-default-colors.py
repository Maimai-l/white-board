BUG = "只导出一页，默认的色彩空间被当成没用到的去掉，别的阅读器里颜色变了（033 的 B14，审查时发现）"
FILE = "whiteboard/pdfresources.py"
OLD = 'if kind == "/ColorSpace" else []'
NEW = "if False else []"
TESTS = ["tests/test_export_needed.py::test_what_a_chosen_page_uses_stays"]
