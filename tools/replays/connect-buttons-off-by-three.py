BUG = "设置里「拷贝」和下面的「前往」右边差 3 个像素（用户 2026-12-25 截图）"
FILE = "whiteboard/web/static/css/mac-library.css"
OLD = ".settings-connect .device-row { min-height: 34px; padding: 0 3px 0 5px;"
NEW = ".settings-connect .device-row { min-height: 34px;"
TESTS = ["tests/e2e/test_ui_hard.py::test_mac_library_with_hard_content"]
