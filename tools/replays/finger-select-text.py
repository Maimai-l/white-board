BUG = "iPad 上手指选不中文字框，没法删（用户 2026-12-21）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = """    // 拿着别的工具时手指也能选中框（watchTaps），格式条照样出来，删除按钮在上面
    if (!target) {"""
NEW = """    if (!target || !this.active) {"""
TESTS = ["tests/e2e/test_text.py::test_a_finger_tap_selects_a_box_with_any_tool_and_its_trash_deletes_it"]
