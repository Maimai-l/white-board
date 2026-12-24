BUG = "Mac 白板库的返回按钮压在绿色窗口按钮上（2026-12-22 测试 Mac 上测出来的）"
FILE = "whiteboard/web/static/css/mac-library.css"
OLD = ".lib-side-top { padding-left: calc(var(--lights) + 18px); }"
NEW = ".lib-side-top { padding-left: calc(var(--lights) - 4px); }"
TESTS = ["tests/e2e/test_mac_library.py::test_the_back_button_sits_beside_the_window_buttons"]
