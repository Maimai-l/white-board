"""端到端测试按文件分片（tests/e2e/conftest.py 的 shard_files）。"""

from __future__ import annotations

import json
from pathlib import Path

from e2e.conftest import DURATIONS, shard_files


def test_every_file_lands_in_exactly_one_shard_and_the_loads_stay_close():
    weights = json.loads(DURATIONS.read_text("utf-8"))
    assigned = shard_files(weights, 3)
    assert set(assigned) == set(weights) and set(assigned.values()) == {1, 2, 3}
    loads = [sum(weights[name] for name, shard in assigned.items() if shard == index) for index in (1, 2, 3)]
    assert max(loads) - min(loads) <= max(weights.values()), loads


def test_the_durations_list_every_e2e_test_file():
    """新加的测试文件不在里面也能分（按平均时长），但缺得多了就分不匀：缺了就重新生成。"""
    files = {path.name for path in Path(DURATIONS).parent.glob("test_*.py")}
    missing = files - set(json.loads(DURATIONS.read_text("utf-8")))
    assert len(missing) <= 3, f"tests/e2e/durations.json 缺 {sorted(missing)}：跑完整的 make e2e 后 make e2e-durations"


def test_shards_are_stable_for_the_same_input():
    weights = {"test_a.py": 5, "test_b.py": 5, "test_c.py": 1}
    assert shard_files(weights, 2) == shard_files(dict(reversed(list(weights.items()))), 2)
