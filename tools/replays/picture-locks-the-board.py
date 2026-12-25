BUG = "035：外框刚好卡在允许的边上，收下了，存盘取整之后不合格，整块白板变成只读"
FILE = "whiteboard/pictures.py"
OLD = "(round(p[at] * codec.QUANT) / codec.QUANT for at in (0, 1, 3, 4))"
NEW = "(p[at] for at in (0, 1, 3, 4))"
TESTS = ["tests/test_pictures.py::test_a_picture_that_was_accepted_can_always_be_read_back"]
