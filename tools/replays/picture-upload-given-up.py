BUG = "035：图片传到一半断了，没有再传，别的设备上永远是灰框"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = "if (answer.status !== 422 && answer.status !== 413) {"
NEW = "if (answer.status >= 500) {"
TESTS = ["tests/e2e/test_pictures.py::test_a_file_that_arrives_half_or_not_at_all_is_sent_again"]
