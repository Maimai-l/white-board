BUG = "只剩一个文件很慢，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'else if (page.loading || page.link === "no") idle = 0;'
NEW = 'else if (page.link === "no") idle = 0;'
TESTS = ["tests/e2e/test_web_bundle.py::test_one_very_slow_file_is_not_a_broken_page"]
