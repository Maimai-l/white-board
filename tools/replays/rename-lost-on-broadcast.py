BUG = "改白板名改到一半，别的设备动了名单，打的字没了（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = 'this.renameText ?? (board.name || "")'
NEW = 'board.name || ""'
TESTS = ["tests/e2e/test_keys_behind.py::test_a_half_typed_name_survives_a_change_made_on_another_device"]
