BUG = "新换的界面卡死，一直没有退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = "        stuck += 1;\n"
NEW = ""
TESTS = ["tests/e2e/test_web_bundle.py::test_a_page_that_hangs_is_given_up_too"]
