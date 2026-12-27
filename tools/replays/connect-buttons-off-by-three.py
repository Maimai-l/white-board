# 截图里的两行 1.3.9 起不在一屏了；同一份名单现在下面是「添加设备」
BUG = "连接面板里「前往」和下面一行的右边差 3 个像素（用户 2026-12-25 截图）"
FILE = "whiteboard/web/static/css/mac.css"
OLD = ".panel-connect .device-row { min-height: 44px; padding: 0 3px 0 5px;"
NEW = ".panel-connect .device-row { min-height: 44px;"
TESTS = ["tests/e2e/test_device_jump.py::test_the_devices_line_up_with_the_row_below_them"]
