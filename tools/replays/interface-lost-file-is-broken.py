BUG = "Wi-Fi 丢了一个脚本，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'said.get("lost") and not error'
NEW = "False and not error"
TESTS = ["tests/e2e/test_web_bundle.py::test_what_is_not_a_broken_page"]
