BUG = "035：电脑的时钟跳到几个月以后，刚删掉、还能撤销的图片马上没了"
FILE = "whiteboard/picturekeep.py"
OLD = "if now - since >= KEEP_SECONDS and rounds >= MIN_ROUNDS and"
NEW = "if now - since >= KEEP_SECONDS and"
TESTS = ["tests/test_picture_keep.py::test_a_clock_that_jumps_ahead_deletes_nothing"]
