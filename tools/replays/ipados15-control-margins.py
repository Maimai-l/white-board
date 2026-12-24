BUG = "iPadOS 15 给按钮和输入框加的外边距没去掉（测试审校 2026-12-24）"
FILE = "whiteboard/web/static/css/base.css"
OLD = ':where(button, select, textarea, input:not([type="checkbox"], [type="radio"])) { margin: 0; }\n'
NEW = ""
TESTS = ["tests/test_styles.py::test_buttons_and_the_search_box_look_the_same_on_ipados_15"]
