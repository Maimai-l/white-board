BUG = "跳到其他设备在看的地方之后不重画：iPad 屏幕中间还是白的（审校 6）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();
      this.renderer.requestView();"""
NEW = """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();"""
TESTS = ["tests/e2e/test_pages_on_screen.py::test_go_draws_what_the_mac_is_looking_at_on_the_ipad"]
