BUG = "Mac 点「前往」跳到 iPad 在看的那一页，屏幕没有重画（审校 6）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();
      this.renderer.requestView();"""
NEW = """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();"""
TESTS = ["tests/e2e/test_pages_on_screen.py::test_go_draws_the_page_the_ipad_was_swiped_to_on_the_mac"]
