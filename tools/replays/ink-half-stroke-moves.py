BUG = "iPad 写到一半，Mac 换了白板，这一笔落到新白板上（033 的 A1）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "next !== this.state.id && this.input.busy()"
NEW = "false"
TESTS = ["tests/e2e/test_lost_ink.py::test_a_stroke_in_progress_stays_on_its_board_when_the_mac_changes_boards"]
