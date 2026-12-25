BUG = "一笔比一页高（边线、大括号、长箭头）时，导出的 PDF 只有它的第一页那么长，下面的漏掉"
FILE = "whiteboard/pagination.py"
OLD = "rest = [box[1] for box in boxes if box[3] > cut]"
NEW = "rest = [box[1] for box in boxes if box[1] >= cut]"
TESTS = [
    "tests/test_pagination.py::test_a_stroke_taller_than_a_page_goes_on_over_the_next_pages",
    "tests/e2e/test_export_dialog_v2.py::test_a_line_taller_than_a_page_is_exported_to_its_end",
]
