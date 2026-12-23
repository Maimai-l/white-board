BUG = "iPad 上改名改到一半，Mac 换了白板：输入框还在，按回车改的是原来那块（1.3.1 审查，036）"
FILE = "whiteboard/web/static/js/ui-touch.js"
OLD = "      this.nameEdit = null; // 白板被换掉了：改到一半的名字不算数\n"
NEW = "      return;\n"
TESTS = ["tests/e2e/test_ipad_corners.py::test_a_name_half_typed_is_dropped_when_the_mac_changes_boards"]
