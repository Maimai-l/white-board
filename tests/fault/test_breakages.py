"""故意把实现改坏，契约测试和故障测试必须变红（改坏的办法在 tests/contract/breakages.py）。

每一种改坏另起一个 pytest，列出的每一条都要失败：有一条照样通过，就是它守不住了。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import breakages
import pytest

ROOT = Path(__file__).resolve().parents[2]
KERNEL = "tests/contract/test_kernel_contract.py::"
POWER = "tests/fault/test_power_cut.py::"
RANDOM = "tests/fault/test_random_sessions.py::test_everyone_ends_up_with_the_same_board"
RESENT = "tests/fault/test_random_sessions.py::test_nothing_acknowledged_is_lost_when_acks_are_lost"

CAUGHT_BY = {
    "twice": [
        KERNEL + "test_the_same_op_sent_twice_in_a_row_changes_nothing_more[add-op0]",
        # 重发了才看得出来，多画的那一份大家都有，所以要和标准答案比
        "tests/fault/test_random_sessions.py::test_resending_is_harmless_when_nobody_else_writes",
    ],
    "half": [KERNEL + "test_every_kind_of_op_gets_the_next_seq_and_can_be_caught_up", RANDOM],
    "unsaved": [KERNEL + "test_what_was_flushed_is_there_after_a_power_cut", RANDOM],
    "failed_is_saved": [
        KERNEL + "test_a_full_disk_is_reported_and_nothing_is_lost",
        POWER + "test_ink_written_while_the_disk_is_full_is_saved_once_there_is_room",
    ],
    "saved_too_much": [KERNEL + "test_saved_is_only_said_for_what_is_on_the_disk_at_that_moment"],
    "torn": [POWER + "test_killed_while_writing_leaves_the_old_board_or_the_new_one[half-written]"],
    "unheard": [RANDOM, RESENT],
    "short": [KERNEL + "test_every_kind_of_op_gets_the_next_seq_and_can_be_caught_up", RANDOM],
    "same_epoch": [KERNEL + "test_what_cannot_be_caught_up_says_so", RANDOM],
    "forgetful": [KERNEL + "test_a_cid_is_still_known_after_the_program_restarts", RESENT],
    "lying": [RANDOM, RESENT],
    "reordered": [KERNEL + "test_every_kind_of_op_gets_the_next_seq_and_can_be_caught_up"],
}


def test_every_breakage_is_tried():
    assert set(CAUGHT_BY) == set(breakages.BREAKAGES)


@pytest.mark.parametrize("name", CAUGHT_BY)
def test_a_broken_implementation_is_caught(name, tmp_path):
    env = {**os.environ, "WB_BREAK": name, "WB_FAULT_SHRINK": "0"}
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--basetemp={tmp_path / 'inner'}"]
    done = subprocess.run([*command, *CAUGHT_BY[name]], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    counted = dict((what, int(count)) for count, what in re.findall(r"(\d+) (\w+)", done.stdout.splitlines()[-1]))
    assert counted.get("failed") == len(CAUGHT_BY[name]) and not counted.get("passed"), (
        f"改坏了 {name}，有测试照样通过：\n{done.stdout[-3000:]}\n{done.stderr[-1000:]}"
    )
