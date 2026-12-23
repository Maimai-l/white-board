BUG = "找不到 Mac 时点「重试」没反应（1.3.1 审查，036 的验收 6）"
FILE = "whiteboard/web/static/js/ui-touch.js"
OLD = 'text: "重试", onclick: () => this.actions.onReconnect() })'
NEW = 'text: "重试" })'
TESTS = ["tests/e2e/test_ipad_corners.py::test_losing_the_mac_turns_the_icon_gray_and_offers_a_retry"]
