"""bug 重放清单（tools/replays/，由 tools/bug_replay.py 读）跟得上代码：每一条要改坏的那段代码还在、只出现一次。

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


def test_every_file_in_the_folder_is_one_replay():
    files = {path.stem for path in (ROOT / "tools" / "replays").iterdir() if path.suffix == ".py"}
    ids = [r.id for r in bug_replay.REPLAYS]
    assert len(ids) > 70 and sorted(ids) == sorted(files)


ONE = 'BUG = "it broke"\nFILE = "a.js"\nOLD = "good"\nNEW = ""\nTESTS = ["tests/e2e/test_x.py::test_y"]\n'


def test_adding_a_replay_is_only_adding_a_file(tmp_path):
    (tmp_path / "from-one-branch.py").write_text(ONE, "utf-8")
    (tmp_path / "from-another.py").write_text(ONE.replace("a.js", "b.js"), "utf-8")
    first, second = bug_replay.load(tmp_path)
    assert (first.id, first.file, second.id, second.file) == ("from-another", "b.js", "from-one-branch", "a.js")
    assert (second.bug, second.old, second.new) == ("it broke", "good", "")
    assert second.tests == ["tests/e2e/test_x.py::test_y"]


@pytest.mark.parametrize(
    "name, text",
    [
        ("no-new.py", ONE.replace('NEW = ""\n', "")),
        ("one-too-many.py", ONE + 'TEST = "typo"\n'),
        ("no-tests.py", ONE.replace('["tests/e2e/test_x.py::test_y"]', "[]")),
        ("tests-not-a-list.py", ONE.replace('["tests/e2e/test_x.py::test_y"]', '"tests/e2e/test_x.py"')),
        ("Bad_Name.py", ONE),
        ("empty.py", ""),
    ],
)
def test_a_replay_written_wrong_is_an_error_that_names_the_file(tmp_path, name, text):
    (tmp_path / name).write_text(text, "utf-8")
    with pytest.raises(ValueError, match=name):
        bug_replay.load(tmp_path)


def test_part_of_an_id_picks_the_replays_that_contain_it(monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(bug_replay, "run", lambda replay: ran.append(replay.id) or "抓住")
    monkeypatch.setattr(bug_replay.subprocess, "run", lambda *a, **k: type("Clean", (), {"stdout": ""}))
    assert bug_replay.main(["text-side", "ruler-portrait"]) == 0
    assert ran == ["ruler-portrait", "text-side-east", "text-side-west"]
    assert bug_replay.main([]) == 0 and len(ran) == 3 + len(bug_replay.REPLAYS)
    capsys.readouterr()
    # 写错了 id 不能报成「0/0 条被抓住」
    assert bug_replay.main(["no-such-replay"]) == 2
    assert "no-such-replay" in capsys.readouterr().err


@pytest.mark.parametrize(
    "new, tests, verdict, said",
    [
        ("value = 2", {"test_a.py": "import product\ndef test_it():\n    assert product.value == 1\n"}, "抓住", ""),
        ("value = 2", {"test_a.py": "import product\ndef test_it():\n    assert product.value\n"}, "放过", ""),
        # 改坏之后连导入都不行：测试没跑，不能算抓住
        ("value = (", {"test_a.py": "import product\ndef test_it():\n    assert product.value == 1\n"}, "坏了", "收集"),
        (
            "value = 2",
            {"test_a.py": "import gone\n", "test_b.py": "def test_it():\n    assert False\n"},
            "坏了",
            "No module named 'gone'",
        ),
        ("value = 2", {"test_a.py::test_gone": "def test_it():\n    assert False\n"}, "坏了", "test_gone"),
        ("value = 2", {"test_a.py": "value = 1\n"}, "坏了", "一个测试也没找到"),
        (
            "value = 2",
            {"test_a.py": "import pytest\ndef test_it():\n    pytest.skip('没有 node')\n"},
            "坏了",
            "没有 node",
        ),
        ("value = 2", {"test_a.py": "def test_it():\n    raise KeyboardInterrupt\n"}, "坏了", "中断"),
        ("value = 2", {"test_a.py": "import os\ndef test_it():\n    os._exit(9)\n"}, "坏了", "退出码 9"),
        ("value = 2", {"test_a.py": "import time\ndef test_it():\n    time.sleep(600)\n"}, "坏了", "还没完"),
    ],
    ids=[
        "fails",
        "passes",
        "broken-import",
        "one-of-two-files",
        "no-such-test",
        "empty",
        "skipped",
        "interrupted",
        "killed",
        "hangs",
    ],
)
def test_only_a_test_that_fails_counts_as_caught(tmp_path, monkeypatch, capsys, new, tests, verdict, said):
    """真的起 pytest 跑一遍。测试没跑成时说是重放坏了，写明原因；不管怎样都把代码还原。"""
    (tmp_path / "product.py").write_text("value = 1\n", "utf-8")
    for name, text in tests.items():
        (tmp_path / name.split("::")[0]).write_text(text, "utf-8")
    monkeypatch.setattr(bug_replay, "ROOT", tmp_path)
    if said == "还没完":
        monkeypatch.setattr(bug_replay, "TIMEOUT", 3)
    replay = bug_replay.Replay("sample", "it broke", "product.py", "value = 1", new, list(tests))
    assert bug_replay.run(replay) == verdict
    out = capsys.readouterr().out
    assert said in out and (verdict == "坏了") == ("sample" in out), out
    assert (tmp_path / "product.py").read_text("utf-8") == "value = 1\n"


def test_a_broken_replay_makes_the_whole_run_fail(monkeypatch, capsys):
    verdicts = {"text-side-east": "坏了"}
    monkeypatch.setattr(bug_replay, "run", lambda replay: verdicts.get(replay.id, "抓住"))
    monkeypatch.setattr(bug_replay.subprocess, "run", lambda *a, **k: type("Clean", (), {"stdout": ""}))
    assert bug_replay.main(["text-side"]) == 1
    out = capsys.readouterr().out
    assert "坏了\ttext-side-east" in out and "1/2 条被测试抓住" in out
