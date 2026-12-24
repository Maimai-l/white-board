BUG = "荧光笔涂上去，底下的字变淡（039，用户 2026-12-24：「荧光笔这些做的太糙了」）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = '  return dark ? "lighten" : "darken";'
NEW = '  return "source-over";'
TESTS = ["tests/e2e/test_brushes.py::test_highlighting_never_fades_the_writing"]
