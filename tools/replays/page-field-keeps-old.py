BUG = "Mac 导出对话框里点一下页码框再打字，接在原来的页码后面（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/ui-export.js"
OLD = "      event.preventDefault();\n      if (document.activeElement === this.pageField) enter();\n"
NEW = "      if (document.activeElement === this.pageField) enter();\n"
TESTS = ["tests/e2e/test_mac_export.py::test_clicking_the_page_field_switches_to_it_and_typing_replaces"]
