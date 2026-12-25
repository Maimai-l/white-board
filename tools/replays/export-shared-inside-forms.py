BUG = "只导出一页，每页包成一个表单、表单共用一份资源的，别的页的图片还在文件里（033 的 B14，审查时发现）"
FILE = "whiteboard/pdfresources.py"
OLD = "        level = [resources for resources in level if isinstance(resources, dict)]\n"
NEW = "        break\n"
TESTS = ["tests/test_export_left_out.py::test_pages_wrapped_in_forms_that_share_their_images"]
