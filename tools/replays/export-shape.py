BUG = "导出和输入对不上，尤其是 PDF 和 PNG（019）"
FILE = "whiteboard/inkpdf.py"
OLD = "    return [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, len(flat) - 2, 3)]"
NEW = "    return [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, len(flat) - 2, 3)][::3]"
TESTS = [
    "tests/e2e/test_export_matches_screen.py::test_the_png_export_draws_the_ink_where_the_screen_does",
    "tests/e2e/test_export_matches_screen.py::test_the_pdf_export_draws_the_ink_where_the_screen_does",
]
