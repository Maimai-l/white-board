BUG = "打开手指书写之后，手指还是圈不了（审校 029 第 7 项）"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = 'if (type === "touch" && !this.input.fingerDraw) {'
NEW = 'if (type === "touch") {'
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_a_finger_draws_the_loop_when_draw_with_finger_is_on"]
