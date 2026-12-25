BUG = "iPad 上一条答题横线写满，马上到另一条线选拼音，没选完页面就没了：写满的那条线的字丢了（024 审查）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "      if (this.syncTimer || this.editor.pending) this.send();\n"
NEW = ""
TESTS = ["tests/e2e/test_text_on_lines.py::test_writing_is_kept_when_the_page_goes_away_while_choosing_pinyin"]
