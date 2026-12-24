BUG = "导出的 PDF 里，涂过荧光笔以后写的字还按荧光笔的方式混色，颜色变了，浅色的字看不见（039 审查）"
FILE = "whiteboard/inkpdf.py"
OLD = """            state[NameObject("/BM")] = NameObject(_BLEND[key[2]])
"""
NEW = """            if key[2] != "n":
                state[NameObject("/BM")] = NameObject(_BLEND[key[2]])
"""
TESTS = ["tests/e2e/test_brushes.py::test_writing_over_the_highlighter_keeps_its_color"]
