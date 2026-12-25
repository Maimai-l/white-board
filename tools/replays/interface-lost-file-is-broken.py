BUG = "Wi-Fi 丢了一个脚本，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'if page.get("lost") and not error'
NEW = "if False and not error"
TESTS = ["tests/e2e/test_web_bundle.py::test_a_file_lost_on_the_way_is_fetched_again_first"]
