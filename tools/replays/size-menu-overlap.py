BUG = "字号菜单里大的几档「文字」叠在一起（用户 2026-12-23 的截图：6.5、8.5、13、19）"
FILE = "whiteboard/web/static/css/app.css"
OLD = ':root[data-chrome="bar"] .menu-item { min-height: 24px;'
NEW = ':root[data-chrome="bar"] .menu-item { height: 24px;'
TESTS = ["tests/e2e/test_ui_states.py::test_mac_text_option_states"]
