BUG = "035：电脑的时钟错一次，刚删掉、还能撤销的图片很快就没了"
FILE = "whiteboard/picturekeep.py"
OLD = "passed = min(max(0.0, now - last), STEP_SECONDS)"
NEW = "passed = max(0.0, now - last) if last < now else 0.0"
TESTS = [
    "tests/test_picture_keep.py::test_a_clock_that_was_wrong_once_deletes_nothing",
    "tests/test_picture_keep.py::test_time_the_app_was_not_running_hardly_counts",
]
