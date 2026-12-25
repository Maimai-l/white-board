BUG = "连着打开两块白板，前一次没有打开，却告诉页面打开了（1.3.1 审查，033 的 A25）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = 'if (turn !== this.turn) throw new Error("superseded");'
NEW = "if (turn !== this.turn) return undefined;"
TESTS = ["tests/e2e/test_embed.py::test_only_the_last_of_two_quick_switches_counts"]
