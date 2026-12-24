BUG = "iPad 白板库顶上的按钮折成两三行：窄的时候搜索不收成图标，和别的挤在一起（018）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "      const tight = libMain.clientWidth < TIGHT_WIDTH;\n"
NEW = "      const tight = false;\n"
TESTS = ["tests/e2e/test_library_back.py::test_the_ipad_bar_is_one_row_at_every_width"]
