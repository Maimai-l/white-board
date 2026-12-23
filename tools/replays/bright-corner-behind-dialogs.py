BUG = "Mac 上打开对话框时，窗口左上角留着一小块没压暗的亮边（2026-12-22 在测试 Mac 上测出来的）"
FILE = "whiteboard/titlebar.py"
OLD = "                view.setHidden_(True)\n"
NEW = "                pass\n"
TESTS = ["tests/test_titlebar.py::test_the_system_outline_is_hidden"]
