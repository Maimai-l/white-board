BUG = "填好的 PDF 表单只导出几页，表单域在 Chrome 里看不见，值也没了（033 的 B12）"
FILE = "whiteboard/formfields.py"
OLD = '    writer.root_object[NameObject("/AcroForm")] = writer._add_object(form)\n'
NEW = ""
TESTS = ["tests/test_export_partial_form.py::test_the_fields_look_the_same_as_on_the_screen"]
