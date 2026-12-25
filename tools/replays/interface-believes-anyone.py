BUG = "局域网里随便发一条请求，好好的补丁就作废（045）"
FILE = "whiteboard/webwatch.py"
OLD = '        if page is None:\n            return "stop" if up else "go"  # 编号不是现在这个服务端给的（应用重启过，或者是编的）：不算数\n'
NEW = '        page = page or _Page(files.build, True, "", 0.0)\n'
TESTS = ["tests/test_web_bundle.py::test_a_made_up_page_changes_nothing"]
