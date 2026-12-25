BUG = "一条线上只有一个词，点「选择」选中了整个答案，接着打字全没了（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = 'root.addEventListener("selectstart", () => this.onSelectStart());'
NEW = 'document.addEventListener("selectionchange", () => this.onSelectStart());'
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_the_system_menu_selects_only_the_word"]
