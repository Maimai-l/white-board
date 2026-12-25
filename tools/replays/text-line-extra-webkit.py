BUG = "Safari 里文字框边框额外卡了一行：行尾垫着的 <br> 被当成字（12-13）"
FILE = "whiteboard/web/static/js/text-editor.js"
OLD = 'const placeholder = last && last.nodeType === 1 && last.tagName === "BR" ? last : null;'
NEW = "const placeholder = null;"
TESTS = ["tests/e2e/test_text.py::test_the_editor_ignores_the_placeholder_break_webkit_puts_inside_a_span"]
