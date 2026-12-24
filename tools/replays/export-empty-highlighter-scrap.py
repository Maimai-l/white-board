BUG = "荧光笔被橡皮切得什么都不剩的碎段，再擦一次以后，那一页导不出来（039 第二轮审查）"
FILE = "whiteboard/inkpdf.py"
OLD = """        if not paths:
            continue  # 荧光笔切碎以后，有的碎段两头一切什么都不剩
"""
NEW = ""
TESTS = ["tests/test_raster_groups.py::test_a_scrap_of_highlighter_with_nothing_left_does_not_stop_the_export"]
