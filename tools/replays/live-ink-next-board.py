BUG = "写到一半换了白板，接着写的那一段在新白板上闪出来"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "if (!this.waiting && !this.passing) this.net.sendLive(msg);"
NEW = "if (!this.passing) this.net.sendLive(msg);"
TESTS = ["tests/e2e/test_lost_ink.py::test_ink_still_being_written_is_not_shown_live_on_the_next_board"]
