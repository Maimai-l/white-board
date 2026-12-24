BUG = "附属模块有一个取不到，整个页面是空的（033 的 B3）"
FILE = "whiteboard/web/static/js/app.js"
OLD = 'import { TOOL_KEYS, UI, installParts } from "./ui.js";'
NEW = 'import { TOOL_KEYS, UI, installParts } from "./ui.js";\nimport "./lasso.js";'
TESTS = ["tests/e2e/test_broken_parts.py::test_with_every_part_refused_the_mac_still_writes_syncs_and_keeps"]
