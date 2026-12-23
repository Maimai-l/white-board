BUG = "名字里直接写着字节 0x80 的，只导出几页时图不见了（033 的 B24）"
FILE = "whiteboard/pdfpages.py"
OLD = '        if "/Resources" in pages[source]:\n'
NEW = "        if False:\n"
TESTS = ["tests/test_export_byte_names.py::test_whatever_the_names_look_like_the_export_is_the_screen"]
