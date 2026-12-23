BUG = "导出的 PDF 里文字永远不加粗（审校 11）"
FILE = "whiteboard/textpdf.py"
OLD = "for run_start, run_end, bold in runs(stroke, start, end, ranges):"
NEW = "for run_start, run_end, bold in ((a, b, False) for a, b, _ in runs(stroke, start, end, ranges)):"
TESTS = ["tests/e2e/test_export_pens_on_screen.py::test_bold_text_is_bold_in_the_export"]
