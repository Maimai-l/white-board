#!/usr/bin/env python3
"""比较两个系统上量到的控件：python3 tools/ipad_sim/compare.py <旧系统的输出> <新系统的输出>

两个系统的字体宽度差几个点是正常的；宽或高差得超过 ``SLACK`` 点，或者一边有、一边没有的控件，报出来并以 1 退出。
"""

import json
import sys
from collections import Counter
from pathlib import Path

SLACK = 12


def load(path):
    for line in Path(path).read_text("utf-8", "replace").splitlines():
        if line.startswith("@@ OK "):
            return json.loads(line[len("@@ OK ") :])
    raise SystemExit(f"{path} 里没有结果：\n" + Path(path).read_text("utf-8", "replace")[-800:])


def differences(old, new):
    found = []
    for state in old:
        a, b = old[state], new[state]
        only = Counter(item[0] for item in a), Counter(item[0] for item in b)
        found += [f"{state}：只有旧系统上有 {name}" for name in only[0] - only[1]]
        found += [f"{state}：只有新系统上有 {name}" for name in only[1] - only[0]]
        if only[0] == only[1]:
            for x, y in zip(a, b):
                if x[0] == y[0] and max(abs(x[3] - y[3]), abs(x[4] - y[4])) > SLACK:
                    found.append(f"{state}：{x[0]} 旧系统 {x[3]}×{x[4]}，新系统 {y[3]}×{y[4]}")
    return found


if __name__ == "__main__":
    before, after = load(sys.argv[1]), load(sys.argv[2])
    problems = differences(before, after)
    print("\n".join(problems))
    print(f"看了 {len(before)} 个界面、{sum(map(len, before.values()))} 个控件，不一样的 {len(problems)} 处")
    raise SystemExit(1 if problems else 0)
