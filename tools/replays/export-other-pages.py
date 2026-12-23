BUG = "只导出一页，文件里还藏着链接指到的那几页（033 的 B14）"
FILE = "whiteboard/pdfpages.py"
OLD = "        if number is None or number in self.table:\n            return\n"
NEW = "        return\n"
TESTS = ["tests/test_export_left_out.py::test_the_pages_that_were_not_chosen_are_not_in_the_file"]
