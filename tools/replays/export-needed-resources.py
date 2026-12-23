BUG = "只导出一页，表单里画的、登记在页面上的图片和字体不见了（033 的 B14，审查时发现）"
FILE = "whiteboard/pdfresources.py"
OLD = '                    if not mine or kind == "/ColorSpace":\n'
NEW = "                    if False:\n"
TESTS = ["tests/test_export_needed.py::test_what_a_chosen_page_uses_stays"]
