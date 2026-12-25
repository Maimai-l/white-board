BUG = "一笔跨过切口（比一页高的边线、大括号，或者写得很密没有空白可切）时，导出的 PDF 漏掉切口下面的部分"
FILE = "whiteboard/pagination.py"
OLD = "rest = [box[1] for box in boxes if box[3] > cut]"
NEW = "rest = [box[1] for box in boxes if box[1] >= cut]"
TESTS = [
    "tests/test_pagination.py::test_a_stroke_taller_than_a_page_goes_on_over_the_next_pages",
    "tests/test_pagination.py::test_nothing_is_left_out_of_a_real_board[letter]",
    "tests/e2e/test_export_dialog_v2.py::test_a_line_taller_than_a_page_is_exported_to_its_end",
]
