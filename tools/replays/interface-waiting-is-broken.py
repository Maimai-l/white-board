BUG = "Mac 读白板慢，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'else if (page.link === "wait")'
NEW = "else if (false)"
TESTS = ["tests/e2e/test_web_bundle.py::test_waiting_for_the_board_is_not_a_broken_page"]
