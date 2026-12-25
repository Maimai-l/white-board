BUG = "Mac 读白板慢，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'page.files !== files || page.up === "waiting"'
NEW = "page.files !== files"
TESTS = ["tests/e2e/test_web_bundle.py::test_waiting_for_the_board_is_not_a_broken_page"]
