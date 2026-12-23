BUG = "更新后，以前打开过的 PDF 在那台设备上还是旧图（033 的「B11 的旧图」）"
FILE = "whiteboard/hub.py"
OLD = "            return models.for_screen(msg)\n"
NEW = "            return msg\n"
TESTS = ["tests/test_page_images.py::test_every_way_a_page_gets_the_board_has_the_version"]
