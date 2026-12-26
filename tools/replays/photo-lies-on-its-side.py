BUG = "竖着拍的手机照片导入后横着（033 的 C5）"
FILE = "whiteboard/docs.py"
OLD = "    atomic_write(path, buffer.getvalue())\n"
NEW = ""
TESTS = ["tests/e2e/test_small_lost_things.py::test_a_photo_taken_upright_is_imported_upright"]
