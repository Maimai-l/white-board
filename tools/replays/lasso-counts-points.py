BUG = "套索只圈住写得慢的一小段，整笔也被选中（046）"
FILE = "packages/inksync/inksync/web/selection.js"
OLD = "  if (kindOf(stroke).traced) return lengthInside(p, count, loop);\n"
NEW = ""
TESTS = ["tests/e2e/test_lasso.py::test_circling_the_slowly_written_fifth_of_a_stroke_does_not_select_it"]
