BUG = "导入对话框里用 Tab 经过页码框，选好的页全部取消"
FILE = "whiteboard/web/static/js/ui-import.js"
OLD = "      this.pageField.value = this.pagesText();\n"
NEW = ""
TESTS = ["tests/e2e/test_keys_behind.py::test_passing_the_page_field_keeps_the_chosen_pages"]
