BUG = "断线时新写的文字框当时就删了，连上之后又冒出来"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = '    if (boxes === "skip") {\n'
NEW = "    if (false) {\n"
TESTS = ["tests/e2e/test_offline_text.py::test_a_box_written_and_deleted_offline_does_not_flash_back"]
