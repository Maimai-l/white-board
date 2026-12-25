BUG = "页面打开到一半换了界面，一半新一半旧（045）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "  if (reloadIfMixed()) return;\n"
NEW = ""
TESTS = ["tests/e2e/test_web_bundle.py::test_a_page_caught_in_the_middle_ends_up_with_one_of_them"]
