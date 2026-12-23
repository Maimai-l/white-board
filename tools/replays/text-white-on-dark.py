BUG = "深色页上的白字画成黑的，看不见（审校 10）"
FILE = "packages/inksync/inksync/web/text.js"
OLD = '  ctx.fillStyle = stroke.color || "#1b1b1f";'
NEW = '  ctx.fillStyle = "#1b1b1f";'
TESTS = ["tests/e2e/test_sync_on_screen.py::test_white_text_on_a_dark_page_can_be_read_on_the_other_screen"]
