BUG = "坐标大到 1e19 的一笔服务端照收，收到的页面卡死（033 的 B5）"
FILE = "packages/inksync/inksync/models.py"
OLD = """    if stroke is None or _too_far(stroke["p"]) or any(_too_far(chain) for chain in stroke.get("m", ())):
"""
NEW = "    if stroke is None:\n"
TESTS = ["tests/e2e/test_offline_state.py::test_one_stroke_the_mac_refuses_does_not_take_the_others_with_it"]
