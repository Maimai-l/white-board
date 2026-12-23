#!/usr/bin/env python3
"""更新日志的条目：每个改动写一个小文件，发正式版时收进 CHANGELOG.md。

几个分支同时改 CHANGELOG.md 的同一节必然冲突，所以平时只加 changelog.d/<分支短名>.md：

    ### Fixed

    - Export: Text in exported PNG files showed the wrong letters.

小节名和条目的写法见 docs/changelog-style.md，tests/test_release_notes.py 会检查。

    python tools/changelog.py collect    收进 CHANGELOG.md 的 (unreleased) 那一节，并删掉小文件
    python tools/changelog.py empty      还有没收的小文件就失败（打 tag 时 CI 用）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
SUBSECTIONS = ["Upgrade notes", "Added", "Changed", "Fixed", "Security", "Removed"]


def fragments(root: Path = ROOT) -> List[Path]:
    return sorted(path for path in (root / "changelog.d").glob("*.md") if path.name != "README.md")


def parse(text: str) -> Dict[str, List[str]]:
    """小节名 → 条目。小节外面的条目是写错了，报出来，不能悄悄丢掉。"""
    out: Dict[str, List[str]] = {}
    name = None
    for line in text.splitlines():
        if line.startswith("### "):
            name = line[4:].strip()
            if name not in SUBSECTIONS:
                raise ValueError(f"小节只能是 {SUBSECTIONS}：{line!r}")
        elif line.startswith("- ") and name:
            out.setdefault(name, []).append(line)
        elif line.strip():
            raise ValueError(f"只能有小节标题和一行一条的条目：{line!r}")
    return out


def collect(changelog: str, texts: Sequence[str]) -> str:
    """把条目加到 (unreleased) 那一节里对应小节的末尾，小节保持规范的顺序。"""
    match = re.search(r"^## \d+\.\d+\.\d+ \(unreleased\)\n", changelog, re.M)
    if not match:
        raise ValueError("CHANGELOG.md 里没有 (unreleased) 的一节")
    following = re.search(r"^## ", changelog[match.end() :], re.M)
    end = match.end() + following.start() if following else len(changelog)
    body = changelog[match.end() : end]
    head = re.split(r"^### ", body, maxsplit=1, flags=re.M)[0].strip()
    sections = parse(body[body.index("### ") :] if "### " in body else "")
    for text in texts:
        for name, entries in parse(text).items():
            sections.setdefault(name, []).extend(entries)
    parts = [head] if head else []
    parts += [f"### {name}\n\n" + "\n".join(sections[name]) for name in SUBSECTIONS if sections.get(name)]
    rest = changelog[end:]
    if not parts:  # 刚发完版，新的一节还是空的
        return changelog[: match.end()] + ("\n" + rest if rest else "")
    return changelog[: match.end()] + "\n" + "\n\n".join(parts) + "\n" + ("\n" + rest if rest else "")


def main(argv: Sequence[str]) -> int:
    command = argv[1] if len(argv) == 2 else ""
    found = fragments()
    if command == "empty":
        for path in found:
            print(f"还没收进 CHANGELOG.md：{path.relative_to(ROOT)}")
        return 1 if found else 0
    if command == "collect":
        target = ROOT / "CHANGELOG.md"
        target.write_text(collect(target.read_text("utf-8"), [p.read_text("utf-8") for p in found]), "utf-8")
        for path in found:
            path.unlink()
        print(f"收了 {len(found)} 个文件")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
