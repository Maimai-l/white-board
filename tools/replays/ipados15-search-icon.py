BUG = "iPadOS 15 的搜索框里多一个放大镜（测试审校 2026-12-24）"
FILE = "whiteboard/web/static/css/base.css"
OLD = 'input[type="search"]::-webkit-search-decoration { display: none; }\n'
NEW = ""
TESTS = ["tests/test_styles.py::test_buttons_and_the_search_box_look_the_same_on_ipados_15"]
