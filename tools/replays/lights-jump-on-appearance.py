BUG = "Mac 开着时切换深浅外观，红绿灯跳到窗口顶边、被切掉一半（2026-12-22 在测试 Mac 上测出来的）"
FILE = "whiteboard/titlebar.py"
OLD = "        def moved(_note: Any) -> None:\n"
NEW = "        def moved(_note: Any) -> None:\n            return\n"
TESTS = ["tests/test_titlebar.py::test_the_lights_go_back_when_the_system_moves_them"]
