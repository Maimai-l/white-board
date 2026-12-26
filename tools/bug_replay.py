"""把用户报过的 bug 重新放回代码里，看测试还抓不抓得住。

每一条是一个真实出过的问题（用户原话在 ``BUG`` 里）：在产品代码里把当初的修复撤掉或改坏
（``FILE`` 里的 ``OLD`` 换成 ``NEW``），跑当初为它写的测试（``TESTS``），测试必须失败。
测试照样通过的就是「放过去了」：那个测试已经保护不了这个修复，要改测试。

只有测试真的失败了（pytest 退出码 1）才算「抓住」。收集出错、写的测试找不到、被中断、超时、跳过这些，
测试根本没跑成，什么也说明不了：算「坏了」，要修这条重放。代码对不上的算「过时」。改坏之前测试就不过的也算
「坏了」：所以先在没改过的代码上把要用的测试一起跑一遍，不过的再单独跑一次确认。

用法::

    python tools/bug_replay.py            # 全部跑一遍
    python tools/bug_replay.py text-line  # 只跑 id 里含这段字的
    python tools/bug_replay.py --shard 2/4  # 只跑四份里的第二份

每条改完马上还原（出错也还原）。运行前工作区里这些文件不能有没提交的改动。

新修一个用户报的 bug 时加一条：新建 ``tools/replays/<id>.py``，写齐下面五项，别的文件都不用动
（一条一个文件，几个分支各加各的不会冲突）。文件名就是 id，只用小写字母、数字和连字符::

    BUG = "用户怎么说的，或者哪一条 backlog"
    FILE = "whiteboard/web/static/js/app.js"
    OLD = "修复里的那段代码，在 FILE 里只出现一次"
    NEW = "改坏之后的样子，删掉就写空串"
    TESTS = ["tests/e2e/test_x.py::test_y"]

写完跑 ``make replay REPLAY=<id>``，要看到「抓住」。
"""

from __future__ import annotations

import os
import re
import runpy
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "tools" / "replays"
FIELDS = ("BUG", "FILE", "OLD", "NEW", "TESTS")


@dataclass(frozen=True)
class Replay:
    id: str
    bug: str  # 用户怎么说的 / 哪一条 backlog
    file: str
    old: str
    new: str
    tests: Sequence[str]


def load(folder: Path = FOLDER) -> List[Replay]:
    """``folder`` 里的每个 .py 是一条，按文件名排。写得不对就报错并说明是哪个文件，不能悄悄少一条。"""
    replays = []
    for path in sorted(folder.glob("*.py")):
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", path.stem):
            raise ValueError(f"{path.name}：文件名就是 id，只用小写字母、数字和连字符")
        values = {name: value for name, value in runpy.run_path(str(path)).items() if not name.startswith("__")}
        if set(values) != set(FIELDS):
            raise ValueError(f"{path.name}：要正好写 {'、'.join(FIELDS)} 这五项，现在是 {'、'.join(values) or '空的'}")
        tests = values["TESTS"]
        if not isinstance(tests, list) or not tests:
            raise ValueError(f"{path.name}：TESTS 要是一个列表，至少写一个测试")
        replays.append(Replay(path.stem, *(values[name] for name in FIELDS)))
    return replays


REPLAYS: List[Replay] = load()

TIMEOUT = 900
# pytest 的退出码：0 全过，1 有测试失败，其余都是没跑成
NOT_RUN = {
    2: "被中断，多半是收集测试时出错",
    3: "pytest 自己出错",
    4: "pytest 不认识给它的参数，多半是写的测试不在了",
    5: "一个测试也没找到",
}


def verdict_of(code: int) -> str:
    return {0: "放过", 1: "抓住"}.get(code, "坏了")


def explain(replay: Replay, reason: str, output: str) -> None:
    """「坏了」的原因和 pytest 最后的输出，写在标准输出里：CI 的摘要只收标准输出。"""
    print(f"{replay.id}：{reason}")
    for line in output.strip().splitlines()[-20:]:
        print(f"    {line}")


def pytest_on(tests: Sequence[str], timeout: Optional[float] = None) -> subprocess.CompletedProcess:
    # 不加 -x：写了几个测试文件时，加了它收集出错也会以 1 退出，和测试失败分不开。
    # 不写字节码：Python 只按修改时间（精确到秒）和长度认缓存，同一秒里改坏、长度又没变的代码会照旧用没改坏的缓存
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rfEs", "-p", "no:cacheprovider", *tests],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=timeout or TIMEOUT,
    )


def red_before(replays: Sequence[Replay]) -> List[str]:
    """没改坏的代码上测试就不过的那几条的 id。这样的改坏之后当然也失败，不能算「抓住」。"""
    tests = sorted({test for replay in replays for test in replay.tests})
    suspects = list(replays)
    try:
        # 一起跑比一条一条跑省很多时间
        done = pytest_on(tests, TIMEOUT * 3)
    except subprocess.TimeoutExpired:
        done = None
    if done and done.returncode == 0:
        return []
    if done and done.returncode == 1:
        failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", done.stdout, re.M)
        suspects = [r for r in replays if any(name.startswith(test) for test in r.tests for name in failed)]
    red = []
    for replay in suspects:
        try:
            alone = pytest_on(replay.tests)
        except subprocess.TimeoutExpired:
            continue  # 改坏之后再跑也会超时，由 run 说明
        if alone.returncode == 1:
            explain(replay, "没改坏的代码上测试就不过", alone.stdout)
            red.append(replay.id)
    return red


def run(replay: Replay) -> str:
    path = ROOT / replay.file
    original = path.read_text(encoding="utf-8")
    if original.count(replay.old) != 1:
        return "过时"  # 代码改过了，这一条要跟着改
    try:
        path.write_text(original.replace(replay.old, replay.new), encoding="utf-8")
        done = pytest_on(replay.tests)
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or b""
        explain(
            replay, f"跑了 {TIMEOUT} 秒还没完", output if isinstance(output, str) else output.decode("utf-8", "replace")
        )
        return "坏了"
    finally:
        path.write_text(original, encoding="utf-8")
    verdict = verdict_of(done.returncode)
    skipped = re.search(r"\b\d+ skipped\b", done.stdout)
    if verdict == "放过" and skipped:  # 缺 node 这类东西时跳过的，退出码也是 0
        explain(replay, "有测试跳过了，没有跑", done.stdout)
        return "坏了"
    if verdict == "坏了":
        reason = NOT_RUN.get(done.returncode, "意外退出")
        explain(replay, f"{reason}（pytest 退出码 {done.returncode}）", done.stdout + done.stderr)
    return verdict


def main(argv: List[str]) -> int:
    # 被终止时（timeout、取消）也走 finally，把改坏的代码还原
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    part, parts = 1, 1
    if argv[:1] == ["--shard"]:
        shard = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", argv[1] if len(argv) > 1 else "")
        if not shard or int(shard[1]) > int(shard[2]):
            print("--shard 后面写第几份/一共几份，例如 2/4", file=sys.stderr)
            return 2
        part, parts, argv = int(shard[1]), int(shard[2]), argv[2:]
    wanted = [r for r in REPLAYS if not argv or any(a in r.id for a in argv)][part - 1 :: parts]
    if not wanted:
        print(f"没有哪一条的 id 里含 {' '.join(argv)}", file=sys.stderr)
        return 2
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", *sorted({r.file for r in wanted})],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        print(f"这些文件有没提交的改动，先提交或还原：\n{dirty}", file=sys.stderr)
        return 2
    bad = 0
    red = red_before(wanted)
    for replay in wanted:
        verdict = "坏了" if replay.id in red else run(replay)
        bad += verdict != "抓住"
        print(f"{verdict}\t{replay.id}\t{replay.bug}", flush=True)
    print(f"{len(wanted) - bad}/{len(wanted)} 条被测试抓住")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
