BUG = "035 审查 B4：图片把磁盘占满，白板存不了盘"
FILE = "whiteboard/picturefiles.py"
OLD = "free - size < MIN_FREE:"
NEW = "free - size < 0:"
TESTS = [
    "tests/test_pictures.py::test_a_nearly_full_disk_takes_no_more_pictures",
]
