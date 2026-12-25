BUG = "035：擦掉写在图片上的字，那里露出白纸"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = "      this._applyTransform(target);\n      drawUnder(target, under, sheets, area);\n"
NEW = ""
TESTS = ["tests/e2e/test_pictures.py::test_erasing_ink_on_a_picture_shows_the_picture_again"]
