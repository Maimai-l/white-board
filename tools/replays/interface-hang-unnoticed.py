BUG = "新换的界面卡死，一直没有退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = "        stuck += 1;\n"
NEW = ""
TESTS = ["tests/e2e/test_web_bundle.py::test_every_kind_of_broken_page_returns_to_the_original"]
