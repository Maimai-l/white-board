BUG = "断线时打字，马上切到别的应用，iPad 收走页面以后最后几个字没了（1.3.1 审查，033 的 A24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = '      if (!document.hidden || this.destroyed) return;\n      this.emit("suspend");\n'
NEW = "      if (!document.hidden || this.destroyed) return;\n"
TESTS = [
    "tests/e2e/test_refresh.py::test_words_typed_right_before_leaving_the_app_are_kept_when_the_system_ends_the_page"
]
