"""两版安装包并排走（tools/mac_app_walk.py）里不用开窗口的部分：名字的差别、没走到的不能当成没变。"""

import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))  # 它按脚本运行，直接 import compare_screens

import mac_app_walk  # noqa: E402

STEPS = [step for step, _, _ in mac_app_walk.STEPS]


@pytest.fixture
def out(tmp_path):
    for side in ("old", "new"):
        (tmp_path / side).mkdir()
        for step in STEPS:
            Image.new("RGB", (200, 100), "white").save(tmp_path / side / f"{step}.png")
            (tmp_path / side / f"{step}.json").write_text(json.dumps(["设置", "导出"]), "utf-8")
    return tmp_path


def test_the_same_version_twice_shows_nothing(out, capsys):
    assert mac_app_walk.compare(out, None) == 0
    assert "名字都一样" in capsys.readouterr().out


def test_names_that_came_or_went_are_listed(out, capsys):
    (out / "new" / "panel.json").write_text(json.dumps(["设置", "热点"]), "utf-8")
    mac_app_walk.compare(out, None)
    said = capsys.readouterr().out
    assert "panel：少了「导出」" in said and "panel：多了「热点」" in said


def test_a_changed_picture_needs_a_reason(out):
    Image.new("RGB", (200, 100), "black").save(out / "new" / "board.png")
    assert mac_app_walk.compare(out, None) == 1
    reasons = out / "reasons.md"
    reasons.write_text("- `board`：深色\n", "utf-8")
    assert mac_app_walk.compare(out, reasons) == 0


@pytest.mark.parametrize("lost", ["old/library.png", "new/library.json"])
def test_a_step_that_was_not_reached_is_not_unchanged(out, lost, capsys):
    (out / lost).unlink()
    assert mac_app_walk.compare(out, None) == 2
    assert "library" in capsys.readouterr().out


def test_the_board_with_ink_opens_and_keeps_its_strokes(tmp_path):
    from whiteboard.store import BoardStore

    data = tmp_path / "data"
    shutil.copytree(mac_app_walk.SAMPLE, data)
    mac_app_walk.add_ink(data)
    store = BoardStore(data)
    assert store.current_id == "walkink00001"
    strokes = store.load_board("walkink00001")[1]
    assert len(strokes) >= 30 and {stroke["tool"] for stroke in strokes} == {"pen", "marker", "highlighter"}


def test_a_window_that_could_not_be_read_is_not_unchanged(out):
    (out / "new" / "board.json").write_text("[]", "utf-8")
    assert mac_app_walk.compare(out, None) == 2
