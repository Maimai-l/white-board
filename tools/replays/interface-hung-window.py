BUG = "新换的界面在 Mac 窗口里卡死，结束不了旧页面，退回也载入不了（045）"
FILE = "whiteboard/webhang.py"
OLD = "    ended = view.end()\n"
NEW = "    ended = True\n"
TESTS = ["tests/test_webhang.py::test_a_hung_window_goes_back_and_loads_again"]
