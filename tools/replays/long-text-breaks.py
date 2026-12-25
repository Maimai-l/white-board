BUG = "长字分段量换行，不和整段里的行核对就用，有的行断在别处（033 待办）"
FILE = "packages/inksync/inksync/web/text.js"
OLD = "  return differs < 0 ? rows.length : differs;"
NEW = "  return Math.max(rows.length - 1, differs);"
TESTS = [
    "tests/e2e/test_long_text.py::test_long_text_breaks_where_measuring_every_character_breaks_it",
]
