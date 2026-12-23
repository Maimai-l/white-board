BUG = "原件里图片的名字是 GBK、Latin-1 编码的，导出的 PDF 里这张图不见了（033 的 B24）"
FILE = "whiteboard/pdfpages.py"
OLD = "    pdfnames.keep_names()\n"
NEW = ""
TESTS = ["tests/test_export_byte_names.py::test_whatever_the_names_look_like_the_export_is_the_screen"]
