BUG = "橡皮还按着、还没到下一帧，页面就关了，擦掉的又回来（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "      this.input.settle(); // 页面要没了，写到哪算到哪\n      this.flushErase();\n"
NEW = ""
TESTS = ["tests/e2e/test_reconnect.py::test_ink_erased_in_the_frame_the_page_goes_away_in_stays_erased"]
