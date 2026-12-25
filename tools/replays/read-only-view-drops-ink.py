BUG = "只读打开一块白板，把这台设备上没送到的笔迹删掉了"
FILE = "packages/inksync/inksync/web/pad.js"
# 两道都撤掉才丢得了：只读的不读出来，读出来了也不发
OLD = "    const pending = this.target.readonly ? [] : await this.restoreUnsent();\n"
NEW = "    this.net._ready = () => this.net.joined && !this.net._loading;\n    const pending = await this.restoreUnsent();\n"
TESTS = ["tests/e2e/test_refresh.py::test_a_read_only_page_leaves_unsent_ink_for_the_page_that_can_send_it"]
