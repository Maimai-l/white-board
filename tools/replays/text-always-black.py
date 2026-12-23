BUG = "屏幕上的文字永远是黑色：红字不红，深色页上的白字消失（审校 10）"
FILE = "packages/inksync/inksync/web/text.js"
OLD = '  ctx.fillStyle = stroke.color || "#1b1b1f";'
NEW = '  ctx.fillStyle = "#1b1b1f";'
TESTS = ["tests/e2e/test_sync_on_screen.py::test_text_turned_red_is_red_on_the_other_screen"]
