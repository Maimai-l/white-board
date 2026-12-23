BUG = "没有删除文本框的选项（026）"
FILE = "whiteboard/web/static/js/text-format.js"
OLD = 'node.style.display = this.state.removable ? "" : "none";'
NEW = 'node.style.display = "none";'
TESTS = ["tests/e2e/test_text.py::test_the_trash_in_the_format_bar_deletes_a_selected_box"]
