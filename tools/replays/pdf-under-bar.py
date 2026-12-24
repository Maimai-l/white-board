BUG = "033 C10：Mac 上导入 PDF 后，第一页最上面一条被顶栏挡住"
FILE = "whiteboard/web/static/js/app.js"
OLD = "    if (this.state.limits || this.state.layers.length) this.viewport.y += this.barHeight(); // 停在页首\n"
NEW = "    if (this.state.limits || this.state.layers.length) return;\n"
TESTS = [
    "tests/e2e/test_under_the_bar.py::test_the_first_line_of_an_imported_pdf_is_not_under_the_bar",
    "tests/e2e/test_under_the_bar.py::test_opening_a_pdf_for_the_first_time_on_another_computer",
]
