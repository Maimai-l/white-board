BUG = "如果电脑没开 ipad 上就卡死：页面载入到一半 Mac 没了，一直空白（027）"
FILE = "whiteboard/web/index.html"
OLD = "  var STALL = 6000;"
NEW = "  var STALL = 600000;"
TESTS = ["tests/e2e/test_mac_offline.py::test_a_page_that_stops_loading_halfway_says_so_and_comes_back_by_itself"]
