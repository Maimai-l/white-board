BUG = "系统菜单里的「全选」只选中了一条线（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = 'root.addEventListener("selectstart", () => this.onSelectStart());'
NEW = ""
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_the_system_menu_selects_the_whole_answer"]
