BUG = "035 审查：网慢时大一点的图两分钟传不完就从头再来，永远传不完"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = "    request.upload.onprogress = moved;\n"
NEW = ""
TESTS = [
    "tests/e2e/test_pictures.py::test_a_large_picture_on_a_slow_network_is_sent_in_one_go",
]
