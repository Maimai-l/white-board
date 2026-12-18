"""bug 重放清单（tools/bug_replay.py）跟得上代码：每一条要改坏的那段代码还在、只出现一次。

重放本身要跑浏览器，发正式版前跑（.github/workflows/test-audit.yml）；这里每次提交都查，
改了被重放的代码却没跟着改清单，马上就红。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("bug_replay", ROOT / "tools" / "bug_replay.py")
bug_replay = importlib.util.module_from_spec(_spec)
sys.modules["bug_replay"] = bug_replay  # dataclass 要在 sys.modules 里找到所在的模块
_spec.loader.exec_module(bug_replay)


@pytest.mark.parametrize("replay", bug_replay.REPLAYS, ids=lambda r: r.id)
def test_each_replay_still_finds_the_code_it_breaks(replay):
    text = (ROOT / replay.file).read_text(encoding="utf-8")
    assert text.count(replay.old) == 1, f"{replay.id}：{replay.file} 里找不到要改坏的那段（或不止一处），跟着代码改清单"
    for test in replay.tests:
        path = test.split("::")[0]
        assert (ROOT / path).exists(), f"{replay.id}：没有 {path}"
        if "::" in test:
            name = test.split("::")[1]
            assert f"def {name}(" in (ROOT / path).read_text(encoding="utf-8"), f"{replay.id}：{path} 里没有 {name}"


def test_replay_ids_are_unique():
    ids = [r.id for r in bug_replay.REPLAYS]
    assert len(ids) == len(set(ids))
