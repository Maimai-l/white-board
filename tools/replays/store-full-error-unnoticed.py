BUG = "浏览器存储满了时，每写一笔页面里就多一个没有人接的错误（2026-12-26 页面报错检查查出）"
FILE = "packages/inksync/inksync/web/cache.js"
OLD = "  done.catch(() => {});\n"
NEW = ""
TESTS = ["tests/e2e/test_refresh.py::test_writing_goes_on_when_the_browser_cannot_store_anything"]
