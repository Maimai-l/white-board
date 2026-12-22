"""WebKit 组的名单（Makefile 的 WEBKIT_CASES）和测试对得上。

名单按名字挑用例，用例改名或删掉之后，那一条就悄悄什么也不跑（2026-12-22 审校发现一条这样的，已经失效一个月）。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def webkit_cases():
    """``make webkit`` 真正传给 ``-k`` 的那一串，由 make 展开。"""
    if shutil.which("make") is None:
        pytest.skip("这台机器上没有 make")
    done = subprocess.run(["make", "-n", "webkit"], cwd=ROOT, capture_output=True, text=True, check=True)
    return re.search(r'-k "([^"]+)"', done.stdout)[1].split(" or ")


def test_every_webkit_case_names_a_test_that_exists():
    names = set()
    for path in (ROOT / "tests" / "e2e").glob("test_*.py"):
        names.add(path.name)
        names.update(re.findall(r"^def (test_\w+)", path.read_text("utf-8"), re.M))
    cases = [case.strip() for case in webkit_cases()]
    assert len(cases) > 40
    missing = [case for case in cases if not any(case in name for name in names)]
    assert not missing, f"Makefile 的 WEBKIT_CASES 里有对不上任何用例的名字：{missing}"
