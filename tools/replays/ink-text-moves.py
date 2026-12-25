BUG = "iPad 正在打字，Mac 换了白板，字落到新白板上（033 的 A1）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = 'app.on("leave", () => this.finish());'
NEW = 'app.on("meta", () => this.finish());'
TESTS = ["tests/e2e/test_lost_ink.py::test_text_being_typed_stays_on_its_board"]
