BUG = "对话框开着时一直按 Tab，焦点走到后面盖住的按钮上"
FILE = "whiteboard/web/static/js/overlays.js"
OLD = """    tabInside(event, top.node);
    return;
"""
NEW = """    return;
"""
TESTS = ["tests/e2e/test_keys_behind.py::test_tab_stays_inside_the_dialog"]
