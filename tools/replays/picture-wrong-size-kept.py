BUG = "035 审查 A1：这台量的图片大小和服务端不一样，错的大小存进了白板"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = "      await this._compare(src, size, answer);\n"
NEW = ""
TESTS = [
    "tests/e2e/test_pictures.py::test_a_picture_the_server_measures_differently_is_put_right",
]
