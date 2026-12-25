BUG = "字旁边有一条贯穿几页的边线时，导出的 PDF 从字中间切开"
FILE = "whiteboard/pagination.py"
OLD = "    if not others:\n        return None\n"
NEW = "    return None\n"
TESTS = ["tests/test_pagination.py::test_a_margin_line_does_not_get_the_writing_beside_it_cut"]
