BUG = "Mac 打开白板库或对话框，颜色条还浮在上面（2026-12-22 测试 Mac 上测出来的）"
FILE = "whiteboard/web/static/css/app.css"
OLD = "  z-index: 1; /* 和笔具盘一样，在白板库（2）和对话框（3）下面 */"
NEW = "  z-index: 5;"
TESTS = ["tests/e2e/test_mac_bar.py::test_the_strip_does_not_float_over_the_library_or_a_dialog"]
