BUG = "033 C10：Mac 点「前往」跳到 iPad 在看的页首，最上面一条被顶栏挡住"
FILE = "whiteboard/web/static/js/app.js"
OLD = "      this.animateView({ ...target, y: target.y + bar });\n"
NEW = "      this.animateView(target);\n"
TESTS = ["tests/e2e/test_under_the_bar.py::test_going_to_the_top_of_a_page_the_ipad_is_on"]
