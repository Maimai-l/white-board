BUG = "iPad 上子菜单开着时，打开它的那一行没有底色（044 画两遍比出来的）"
FILE = "whiteboard/web/static/css/menus.css"
OLD = ':root[data-role="ipad"] .menu-item:active,\n:root[data-role="ipad"] .menu-item.open {'
NEW = ':root[data-role="ipad"] .menu-item:active {'
TESTS = ["tests/e2e/test_ui_hard.py::test_ipad_library_with_hard_content"]
