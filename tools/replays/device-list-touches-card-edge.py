BUG = "白板库的设置里，「其他设备」的标题和图标贴着卡片左边，「前往」压在右边框上（用户 2026-12-25 截图）"
FILE = "whiteboard/web/static/css/mac-library.css"
OLD = ':root[data-chrome="bar"] .settings-card > .device-list { margin: 0 0 0 12px; padding: 10px 0 4px; border-top-color: var(--mac-line-2); }'
NEW = ""
TESTS = [
    "tests/e2e/test_library_settings.py::test_other_devices_keep_their_distance_from_the_edge_of_the_card",
    "tests/e2e/test_ui_states.py::test_browser_on_a_computer_library_settings[mac]",
]
