BUG = "断线期间别处换了背景又改了名，连上以后还显示旧名字（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = '    if (meta && (msg.ops || []).some((op) => op.op === "meta")) this.showMeta(meta);\n'
NEW = ""
TESTS = ["tests/e2e/test_offline_state.py::test_a_name_changed_in_the_library_while_offline_shows_after_reconnecting"]
