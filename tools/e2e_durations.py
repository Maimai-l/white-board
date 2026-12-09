"""从端到端测试的 JUnit 报告算出每个测试文件跑了多少秒，打印成 JSON（tests/e2e/durations.json）。

CI 把端到端测试按文件分到几台机器上（tests/e2e/conftest.py 的 WB_E2E_SHARD），按这份时长分，
各台机器差不多同时跑完。加了很多用例、分得明显不匀时用 ``make e2e-durations`` 重新生成。
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter


def durations(paths):
    total: Counter = Counter()
    for path in paths:
        for case in ET.parse(path).iter("testcase"):
            # classname 是 tests.e2e.test_sync 这样的模块路径
            module = case.get("classname", "").split(".")[-1]
            if module.startswith("test_"):
                total[f"{module}.py"] += float(case.get("time") or 0)
    return {name: round(seconds, 1) for name, seconds in sorted(total.items())}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("用法：e2e_durations.py reports/e2e*.xml")
    print(json.dumps(durations(sys.argv[1:]), ensure_ascii=False, indent=1))
