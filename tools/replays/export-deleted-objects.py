BUG = "追加保存时删掉的内容，导出的 PDF 里又出现了（033 的 B23）"
FILE = "whiteboard/pdfpages.py"
OLD = "                    if value == 0:\n"
NEW = "                    if False:\n"
TESTS = ["tests/test_export_appended.py::test_a_deleted_object_does_not_come_back"]
