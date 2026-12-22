#!/usr/bin/env python3
"""列出 docs/backlog/ 里每条需求的状态（make backlog）。状态只写在各自的文件里，不另抄一张表。

没做完的在前，按「优先：」排（数字小的先做，没写的排在后面）；加 --all 连完成的一起列。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import List, NamedTuple, Sequence

FOLDER = Path(__file__).resolve().parents[1] / "docs" / "backlog"


class Entry(NamedTuple):
    name: str
    title: str
    status: str
    priority: int

    @property
    def done(self) -> bool:
        return self.status.startswith(("完成", "暂缓"))


def read(path: Path) -> Entry:
    text = path.read_text("utf-8")
    title = re.search(r"^# (.+)$", text, re.M)
    line = re.search(r"^状态：(.+)$", text, re.M)
    if not title or not line:
        raise ValueError(f"{path.name}：缺标题或「状态：」那一行（格式见 docs/backlog/README.md）")
    priority = re.search(r"优先：(\d+)", line.group(1))
    status = re.split(r"　+(?:优先|来源)：", line.group(1))[0].strip()
    return Entry(path.stem, title.group(1).strip(), status, int(priority.group(1)) if priority else 99)


def entries(folder: Path = FOLDER) -> List[Entry]:
    found = [read(path) for path in sorted(folder.glob("[0-9][0-9][0-9]-*.md"))]
    return sorted(found, key=lambda e: (e.done, e.priority, e.name))


def main(argv: Sequence[str]) -> int:
    for entry in entries():
        if entry.done and "--all" not in argv:
            continue
        print(f"{entry.name[:3]}  {entry.title}\n     {entry.status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
