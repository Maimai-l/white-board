"""tools/backlog.py：每条需求的状态只写在各自的文件里，列得出来、格式对。"""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("backlog", ROOT / "tools" / "backlog.py")
backlog = importlib.util.module_from_spec(spec)
sys.modules["backlog"] = backlog
spec.loader.exec_module(backlog)


def test_every_backlog_file_can_be_listed():
    found = backlog.entries()
    assert len(found) == len(list(backlog.FOLDER.glob("[0-9]*.md")))
    numbers = [entry.name[:3] for entry in found]
    assert len(set(numbers)) == len(numbers), "编号重复了"


def test_open_items_come_first_by_priority(tmp_path):
    for name, status in {
        "001-a": "完成　　来源：x",
        "002-b": "待办　　来源：x",
        "003-c": "进行中　　优先：1　　来源：x",
    }.items():
        (tmp_path / f"{name}.md").write_text(f"# {name}\n\n状态：{status}\n", "utf-8")
    assert [entry.name for entry in backlog.entries(tmp_path)] == ["003-c", "002-b", "001-a"]
    assert backlog.entries(tmp_path)[0].status == "进行中"
