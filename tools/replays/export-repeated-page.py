BUG = "原件里同一个页对象当了两页用，导出后两页都是后一页的笔迹（033 的 B9）"
FILE = "whiteboard/docs.py"
OLD = "        _separate_pages(writer)\n"
NEW = ""
TESTS = ["tests/test_export_odd_pages.py::test_a_page_object_used_twice_keeps_the_ink_of_each_page"]
