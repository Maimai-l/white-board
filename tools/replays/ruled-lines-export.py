BUG = "答题横线上的字，屏幕上对齐、导出后压线（024）"
FILE = "whiteboard/textpdf.py"
OLD = "return float(spacing) if spacing else font_size(stroke) * LINE_HEIGHT"
NEW = "return font_size(stroke) * LINE_HEIGHT"
TESTS = ["tests/e2e/test_text_on_lines.py::test_exports_put_the_words_on_the_rules_too"]
