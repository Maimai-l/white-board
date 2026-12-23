BUG = "没有笔具盘的平板上，屏幕键盘一弹出来「更多」就关了，改不了白板的名字（1.3.1 审查，036）"
FILE = "whiteboard/web/static/js/ui-touch.js"
OLD = "    if (this.nameEdit) this.placePanel(this.panel);\n    else this.closePanel();\n"
NEW = "    this.closePanel();\n"
TESTS = ["tests/e2e/test_ipad_corners.py::test_the_keyboard_does_not_close_the_name_field_on_other_tablets"]
