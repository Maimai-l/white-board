BUG = "写在原件批注、表单域上面的笔迹，导出 PDF 后被盖住（033 的 B10）"
FILE = "whiteboard/annots.py"
OLD = '    if not touched:\n        return b"", {}\n'
NEW = '    if True:\n        return b"", {}\n'
TESTS = [
    "tests/test_export_over_annotations.py::test_ink_over_an_annotation_stays_on_top",
    "tests/test_export_over_annotations.py::test_ink_over_a_form_field_stays_on_top",
]
