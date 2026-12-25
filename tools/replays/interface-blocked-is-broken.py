BUG = "WebSocket 被拦了，换回哪一份都一样，好好的界面被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'else if (page.loading || page.link === "no") idle = 0;'
NEW = "else if (page.loading) idle = 0;"
TESTS = ["tests/e2e/test_web_bundle.py::test_a_blocked_websocket_is_not_a_broken_page"]
