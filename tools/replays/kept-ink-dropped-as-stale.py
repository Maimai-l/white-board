BUG = "留着再试的笔迹，另开一个标签页看一眼又关掉，就被当成旧连接上的丢掉"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    return [...this._recent.map(({ item }) => item), ...this.outbox].flatMap((item) => [item.cid, ...(item.covers || [])]);"
NEW = "    return this.outbox.filter((item) => !item.held).map((item) => item.cid);"
TESTS = ["tests/e2e/test_ink_kept.py::test_ink_kept_for_later_survives_another_tab"]
