BUG = "iPad 断线的时间也算进去，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = '        .catch(function (err) { console.warn("webwatch Mac 没有回音，这一秒不算", err); })'
NEW = "        .catch(function () { count(true); })"
TESTS = ["tests/e2e/test_web_bundle.py::test_time_that_passes_without_blame_is_not_counted"]
