BUG = "换了界面，开着的页面不知道自己旧了（045）"
FILE = "whiteboard/server.py"
OLD = "    files.on_switch.append(lambda _window: _reconnect(app))\n"
NEW = ""
TESTS = ["tests/e2e/test_web_bundle.py::test_open_pages_move_to_the_new_interface"]
