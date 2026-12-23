BUG = "引用里的世代写错或者是旧的，导出的 PDF 里字体、图片不见了（033 的 B26）"
FILE = "whiteboard/pdfpages.py"
OLD = "    reader.settle_numbers()\n"
NEW = ""
TESTS = [
    "tests/test_export_references.py::test_a_number_is_one_object_whatever_the_reference_says",
    "tests/test_export_references.py::test_an_old_reference_in_a_list_does_not_take_the_new_object_away",
]
