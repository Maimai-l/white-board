BUG = "回执丢了的一笔，重连后被排到别人先写的下面（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "this.state.add([...numbered, ...added])"
NEW = "this.state.add([...added])"
TESTS = ["tests/e2e/test_reconnect.py::test_ink_whose_receipt_was_lost_takes_its_place_above_what_came_first"]
