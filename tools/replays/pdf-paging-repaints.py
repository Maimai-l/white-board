BUG = "目前 pdf 阅读，翻页性能问题还是比较严重，ipad 很容易卡顿（backlog 031）"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = "      this.imagesDirty = true;\n    });\n"
NEW = "      this.imagesDirty = true;\n      this.requestFull();\n    });\n"
TESTS = ["tests/e2e/test_pdf_paging.py::test_turning_fifteen_pages_never_repaints_the_screen_under_the_finger"]
