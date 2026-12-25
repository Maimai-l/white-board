BUG = "Mac：选项条正在出现时点开面板，面板贴到选项条上"
FILE = "whiteboard/web/static/js/ui-settings.js"
OLD = "      top = Math.max(top, strip.offsetTop + strip.offsetHeight + 8);"
NEW = "      top = Math.max(top, strip.getBoundingClientRect().bottom + 8);"
TESTS = ["tests/e2e/test_mac_panels.py::test_a_panel_opened_while_the_options_come_in_keeps_its_distance"]
