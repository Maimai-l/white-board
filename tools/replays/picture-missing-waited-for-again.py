BUG = "035 审查 B7：有一张图取不到，每次换白板多等一秒半"
FILE = "packages/inksync/inksync/web/picture-files.js"
OLD = "timeout < Infinity && slotsOf(src)"
NEW = "timeout < 0 && slotsOf(src)"
TESTS = [
    "tests/e2e/test_pictures.py::test_a_picture_that_is_not_there_is_not_waited_for_again",
]
