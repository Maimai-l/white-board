BUG = "035 审查 B1：拷贝日志里有图片的完整名字，凭它能取走图片"
FILE = "whiteboard/recentlog.py"
OLD = "(?<![0-9a-f])([0-9a-f]{8})[0-9a-f]{32}(?![0-9a-f])"
NEW = "(?<![0-9a-f])([0-9a-f]{8})[0-9a-f]{99}(?![0-9a-f])"
TESTS = [
    "tests/test_recentlog.py::test_names_of_pictures_are_cut_short",
]
