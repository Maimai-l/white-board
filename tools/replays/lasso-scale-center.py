BUG = "套索拖角以中心缩放，对角也跟着动（审校 16）"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = "const anchor = corners[3 - hit];"
NEW = "const anchor = [(corners[0][0] + corners[3][0]) / 2, (corners[0][1] + corners[3][1]) / 2];"
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_the_opposite_corner_stays_put_while_a_corner_is_dragged"]
