BUG = "P M H E L T 切工具（025）"
FILE = "whiteboard/web/static/js/app.js"
OLD = 'const tool = Object.keys(TOOL_KEYS).find((name) => TOOL_KEYS[name] === key) || (key === "V" ? "lasso" : null);'
NEW = "const tool = null;"
TESTS = ["tests/e2e/test_chrome.py::test_single_letter_keys_pick_tools"]
