BUG = "033 C10：点「回到内容」，页首被 Mac 的顶栏挡住一条"
FILE = "whiteboard/web/static/js/app.js"
OLD = "    this.viewport.fit(bounds, this.renderer.viewW, this.renderer.viewH - bar);\n    this.viewport.y += bar;\n"
NEW = "    this.viewport.fit(bounds, this.renderer.viewW, this.renderer.viewH);\n"
TESTS = ["tests/e2e/test_under_the_bar.py::test_back_to_content_keeps_a_whole_page_clear_of_the_bar"]
