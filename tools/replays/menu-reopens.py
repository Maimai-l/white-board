BUG = "Mac 缩放菜单开着时再点一次百分比，关了马上又弹出来（025 第三步）"
FILE = "whiteboard/web/static/js/ui-menu.js"
OLD = "  if (toggle && open && open.anchor === at) {"
NEW = "  if (false) {"
TESTS = ["tests/e2e/test_mac_panels.py::test_a_second_click_on_the_button_closes_its_menu"]
