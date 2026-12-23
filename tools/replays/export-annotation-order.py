BUG = "批注叠在一起，只写到上面那个，导出 PDF 后下面那个反过来盖住它（033 的 B10）"
FILE = "whiteboard/annots.py"
OLD = "    touched = _with_below(found, _touched(found, strokes, origin, geometry[1], geometry[2]))\n"
NEW = "    touched = _touched(found, strokes, origin, geometry[1], geometry[2])\n"
TESTS = ["tests/test_export_over_annotations.py::test_annotations_keep_their_order"]
