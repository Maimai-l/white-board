BUG = "改名时输入法还在选词，别的设备动了名单，选词被打断（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "if (this.composing) this.boardsStale = true;\n    else if"
NEW = "if"
TESTS = ["tests/e2e/test_keys_behind.py::test_picking_characters_is_not_cut_off_by_another_device"]
