BUG = "同一个浏览器开两个标签页，前一个收不到更新、还显示在线（033 的 A12）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "clientId: `${deviceClientId()}-${uid(6)}`,"
NEW = "clientId: deviceClientId(),"
TESTS = ["tests/e2e/test_refresh.py::test_two_tabs_of_one_browser_both_stay_up_to_date"]
