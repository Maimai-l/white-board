BUG = "iPhone 的 HEIC 照片能贴到页上，却不能导入成新白板"
FILE = "whiteboard/docs.py"
OLD = "IMPORT_SUFFIXES = SUFFIXES | HEIC_SUFFIXES\n"
NEW = "IMPORT_SUFFIXES = SUFFIXES\n"
TESTS = ["tests/e2e/test_small_lost_things.py::test_an_iphone_heic_photo_opens_as_a_board"]
