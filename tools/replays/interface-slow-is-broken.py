BUG = "网慢、文件一个个慢慢到，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = "if (page.files !== files) idle = waited = 0;"
NEW = "if (false) idle = waited = 0;"
TESTS = ["tests/e2e/test_web_bundle.py::test_time_that_passes_without_blame_is_not_counted"]
