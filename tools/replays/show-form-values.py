BUG = "PDF 表单里已经填好的内容，屏幕上看不见（033 的 B11）"
FILE = "whiteboard/docs.py"
OLD = "                if _has_fields(pdf, page):\n"
NEW = "                if False:\n"
TESTS = ["tests/test_export_over_annotations.py::test_a_filled_form_shows_in_the_thumbnail_and_the_import_dialog"]
