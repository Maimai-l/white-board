BUG = "网慢、文件还没到齐，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'page.files !== files || page.up === "waiting"'
NEW = 'page.up === "waiting"'
TESTS = ["tests/e2e/test_web_bundle.py::test_a_slow_machine_is_not_a_broken_page"]
