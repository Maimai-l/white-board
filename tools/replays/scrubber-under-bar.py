BUG = "033 C10：拖页码滑条停到某一页，那一页最上面一条被 Mac 的顶栏挡住"
FILE = "whiteboard/web/static/js/page-scrubber.js"
OLD = "v.y = app.barHeight() + TOP_GAP - layer.y * v.scale;"
NEW = "v.y = TOP_GAP - layer.y * v.scale;"
TESTS = ["tests/e2e/test_under_the_bar.py::test_the_page_scrubber_stops_at_the_first_line"]
