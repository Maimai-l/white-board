BUG = "点很稀的一笔擦掉一段，剩下的线会挪位置（043，做的时候发现）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  if (!isEven(stroke) && isSparse(stroke)) {\n"
NEW = "  if (false) {\n"
TESTS = ["tests/e2e/test_sparse_ink.py::test_rubbing_out_a_part_does_not_move_the_rest"]
