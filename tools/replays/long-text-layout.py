BUG = "没有换行符的一整段长字，排版的时间按字数的平方涨，写完要卡几秒（033 待办）"
FILE = "packages/inksync/inksync/web/text.js"
OLD = "  if (text.length > PIECE_LEAST) readInPieces("
NEW = "  if (text.length < 0) readInPieces("
TESTS = [
    "tests/e2e/test_long_text.py::test_four_times_the_text_takes_about_four_times_the_work",
]
