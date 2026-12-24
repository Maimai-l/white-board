BUG = "普通白板第一次在 Mac 上打开，最上面的字在顶栏底下（测试审校 2026-12-24）"
FILE = "whiteboard/web/static/js/app.js"
OLD = '    else if (this.role !== "ipad") this.fitBelowBar(contentBounds(this.state));\n'
NEW = ""
TESTS = ["tests/e2e/test_under_the_bar.py::test_a_board_seen_for_the_first_time_on_the_mac_is_clear_of_the_bar"]
