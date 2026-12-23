BUG = "追加保存过的表单（macOS 的「预览」），导出 PDF 后填的值看不见（033 的 B15）"
FILE = "whiteboard/pdfpages.py"
OLD = "            del reader.resolved_objects[key]\n"
NEW = "            pass\n"
TESTS = ["tests/test_export_appended.py::test_the_last_version_of_every_object_is_exported"]
