BUG = "Mac 应用的窗口把自己当成电脑上的浏览器：顶栏没有「连接其他设备」，设置里只有「连接」和「反馈」（用户 2026-12-25 截图）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "    this.joinWindow();\n"
NEW = ""
TESTS = ["tests/e2e/test_library_settings.py::test_the_library_has_settings_at_the_bottom_left"]
