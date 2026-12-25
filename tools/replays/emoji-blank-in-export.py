BUG = "文字框里的彩色表情在 Mac 上导出是空白，也搜不到（033 的 B19）"
FILE = "whiteboard/textpdf.py"
OLD = "    return emoji.picture(text, fs)"
NEW = "    return None"
TESTS = ["tests/test_export_emoji.py::test_an_emoji_is_drawn_where_it_belongs_and_reads_as_itself"]
