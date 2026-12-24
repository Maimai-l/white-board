BUG = "界面字比访达的粗（025）"
FILE = "whiteboard/web/static/css/mac-export.css"
OLD = (
    "  font-family: system-ui, -apple-system, BlinkMacSystemFont, sans-serif;\n  font-size: 13px;\n  font-weight: 400;"
)
NEW = '  font-family: -apple-system, "PingFang SC", sans-serif;\n  font-size: 14px;\n  font-weight: 500;'
TESTS = ["tests/e2e/test_chrome.py::test_mac_interface_text_is_the_regular_system_font"]
