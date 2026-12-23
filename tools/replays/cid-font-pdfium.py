BUG = "Mac 上导出的 PNG 里文字只剩几个「A」（苹方按 CID 编号，子集的 CID 和字形序号对不上）"
FILE = "whiteboard/textpdf.py"
OLD = "    _renumber_cids(font)\n"
NEW = ""
TESTS = ["tests/test_textpdf.py::test_a_cid_keyed_font_draws_each_letter_with_its_own_glyph"]
