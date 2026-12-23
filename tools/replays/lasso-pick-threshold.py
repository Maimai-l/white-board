BUG = "套索圈中的门槛从一半改成两成（审校 15）"
FILE = "packages/inksync/inksync/web/selection.js"
OLD = "export const PICK_FRACTION = 0.5;"
NEW = "export const PICK_FRACTION = 0.2;"
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_a_loop_takes_a_stroke_when_more_than_half_of_it_is_inside"]
