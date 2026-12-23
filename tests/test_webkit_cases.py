"""WebKit 组（``make webkit``）由用例上的 ``@pytest.mark.webkit`` 决定，不再靠一份写在别处的名单。

以前的名单在 Makefile 里按名字挑用例，用例改名或删掉之后，那一条就悄悄什么也不跑
（2026-12-22 审校发现一条这样的，已经失效一个月）。
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT / "tests" / "e2e"


def webkit_command():
    """``make webkit`` 真正传给 pytest 的参数，由 make 展开。"""
    if shutil.which("make") is None:
        pytest.skip("这台机器上没有 make")
    done = subprocess.run(["make", "-n", "webkit"], cwd=ROOT, capture_output=True, text=True, check=True)
    # 从 make unit 里跑时，前后还有 make 自己打印的「Entering directory」
    lines = [line for line in done.stdout.splitlines() if line.startswith("WB_BROWSER=webkit ")]
    assert len(lines) == 1, done.stdout
    words = shlex.split(lines[0])
    return [word for word in words[words.index("pytest") + 1 :] if not word.startswith("--junitxml")]


def collect(*args):
    """这些参数会选中哪些用例（只收集，不开浏览器），去掉参数化的部分。"""
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-p", "no:cacheprovider", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "WB_BROWSER": "webkit"},
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return {line.split("[")[0] for line in done.stdout.splitlines() if "::" in line}


def marked():
    """源码里带标记的用例：标在用例上，或者用 ``pytestmark`` 标整个文件。"""
    found = set()
    for path in E2E.glob("test_*.py"):
        text = path.read_text("utf-8")
        whole = re.search(r"^pytestmark = pytest\.mark\.webkit$", text, re.M)
        for marks, name in re.findall(r"^((?:@.*\n)*)def (test_\w+)", text, re.M):
            if whole or "@pytest.mark.webkit\n" in marks:
                found.add(f"tests/e2e/{path.name}::{name}")
    return found


def test_make_webkit_runs_exactly_the_marked_tests():
    chosen = collect(*webkit_command())
    assert len(chosen) > 40
    assert chosen == marked()


def test_a_misspelled_mark_is_an_error_instead_of_a_test_that_never_runs(tmp_path):
    (tmp_path / "test_typo.py").write_text(
        "import pytest\n\n\n@pytest.mark.webkti\ndef test_it():\n    pass\n", encoding="utf-8"
    )
    with pytest.raises(AssertionError, match="webkti"):
        collect(*webkit_command(), str(tmp_path))
