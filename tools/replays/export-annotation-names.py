BUG = "导出过的 PDF 再导入、写字、再导出，上次画进页面的批注变成了另一个批注的样子（033 的 B10）"
FILE = "whiteboard/annots.py"
OLD = "        while name in taken and taken.raw_get(name) != ref:\n"
NEW = "        while False:\n"
TESTS = [
    "tests/test_export_over_annotations.py::test_annotations_drawn_by_an_earlier_export_keep_their_look",
]
