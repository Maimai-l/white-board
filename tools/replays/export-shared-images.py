BUG = "只导出一页，各页共用一份资源的，整份文档的图片都在文件里（033 的 B14）"
FILE = "whiteboard/pdfresources.py"
OLD = "        if mark in strange:\n"
NEW = "        if False:\n"
TESTS = ["tests/test_export_left_out.py::test_the_pages_that_were_not_chosen_are_not_in_the_file"]
