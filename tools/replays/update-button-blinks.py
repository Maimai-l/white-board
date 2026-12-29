BUG = "配对后同步一有变化，设置里 iPad 版本旁边的「更新」就闪一下（用户 2026-12-28）"
FILE = "whiteboard/web/static/js/ui-touch.js"
OLD = "    show(this.shellShown || null);\n"
NEW = "    show((this.shellShown = null));\n"
TESTS = ["tests/e2e/test_pairing_ipad.py::test_the_update_button_stays_while_syncing"]
