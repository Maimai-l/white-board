BUG = "页面边界反着写的 PDF，导出后笔迹不见了，也不报错（033 的 B2）"
FILE = "whiteboard/inkpdf.py"
OLD = """    left, right = min(x0, x1), max(x0, x1)
    bottom, top = min(y0, y1), max(y0, y1)
    return (left, bottom, right, top) if left < right and bottom < top else None"""
NEW = "    return x0, y0, x1, y1"
TESTS = ["tests/test_export_odd_pages.py::test_ink_lands_where_the_screen_shows_it"]
