BUG = "断线时改文字框，刚打完就刷新，最后几个字丢了（033 的 A24）"
FILE = "whiteboard/web/static/js/app.js"
OLD = '    this.on("suspend", () => this.text.flush());\n'
NEW = ""
TESTS = ["tests/e2e/test_refresh.py::test_words_just_typed_offline_are_there_after_a_refresh"]
