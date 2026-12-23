BUG = "带表情的文字加粗，重新打开之后粗体没了（做 034 同步内核原型时查出：位置按字数算，一个表情少算一个）"
FILE = "packages/inksync/inksync/models.py"
OLD = "    length = utf16_length(text)"
NEW = "    length = len(text)"
TESTS = ["tests/e2e/test_text_emoji.py::test_bold_next_to_emoji_is_still_there_after_reopening"]
