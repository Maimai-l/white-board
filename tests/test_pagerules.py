"""从 PDF 页面里找答题横线（whiteboard/pagerules.py、docworker.page_marks）：哪些算，哪些不算。

页面上点一条线会怎样在 tests/e2e/test_text_on_lines.py。
"""

from __future__ import annotations

import pytest

from lined_pdf import GAP, HIGH, LEFT, RIGHT, ROWS, dotted, full_stops, page_pdf, solid, underscores, words
from whiteboard import docs

pytest.importorskip("pypdfium2")

MANY = "answer text that fills most of the width of the line it is written on"


def rules(tmp_path, *content, rotate=0):
    path = tmp_path / "a.pdf"
    path.write_bytes(page_pdf(" ".join(content), rotate))
    return docs.page_marks(path, 0)["rules"]


def bars(ys, left=LEFT, right=RIGHT):
    return " ".join(f"0 g {left} {HIGH - y - 0.25} {right - left} 0.5 re f" for y in ys)


def dashed(ys):
    return f"[2 3] 0 d {solid(ys)} [] 0 d"


def round_dots(ys):
    """圆头的零长线段连成的点线。"""
    dots = (f"{x} {HIGH - y} m {x} {HIGH - y} l" for y in ys for x in range(int(LEFT), int(RIGHT) + 1, 4))
    return f"1 J 1 w {' '.join(dots)} S 0 J"


@pytest.mark.parametrize("rotate", [0, 90])
@pytest.mark.parametrize("draw", [solid, dotted, dashed, bars, round_dots, underscores, full_stops])
def test_evenly_spaced_rules_are_one_row(tmp_path, draw, rotate):
    [[left, right, *ys]] = rules(tmp_path, words(LEFT, 180, "Question"), draw(ROWS), rotate=rotate)
    assert (left, right) == pytest.approx((LEFT, RIGHT), abs=4)
    assert ys == pytest.approx(ROWS, abs=1)


def test_rules_inside_a_form_xobject_are_scaled_with_it(tmp_path):
    """整页内容包了一层变换（很多软件这样导出）：按看到的位置算。"""
    inside = " ".join(f"120 {2 * (HIGH - y)} m 1040 {2 * (HIGH - y)} l S" for y in ROWS[:3])
    [[left, right, *ys]] = rules(tmp_path, f"q 0.5 0 0 0.5 0 0 cm {inside} Q")
    assert [left, right, *ys] == pytest.approx([60, 520, *ROWS[:3]], abs=0.2)


def test_two_questions_are_two_rows(tmp_path):
    second = [y + 5 * GAP + 40 for y in ROWS[:3]]
    found = rules(tmp_path, solid(ROWS[:4]), solid(second))
    assert [len(row) - 2 for row in sorted(found, key=lambda row: row[2])] == [4, 3]
    # 上面隔得远的一条不拖累下面这一排
    found = rules(tmp_path, solid([150, *ROWS[:4]]))
    assert sorted(len(row) - 2 for row in found) == [1, 4]


def test_uneven_rules_stand_alone(tmp_path):
    assert sorted(row[2:] for row in rules(tmp_path, solid([220, 262, 290, 345]))) == [
        pytest.approx([y]) for y in (220, 262, 290, 345)
    ]


@pytest.mark.parametrize(
    "content",
    [
        # 表格：竖线碰着
        solid(ROWS) + f" {LEFT} {HIGH - ROWS[0]} m {LEFT} {HIGH - ROWS[-1]} l S",
        " ".join(f"1 w {LEFT} {HIGH - y} 200 {GAP} re S" for y in ROWS),
        # 只有横线的表格：每一行都写着字
        " ".join(f"{words(LEFT, y - 6, MANY)} {solid([y])}" for y in ROWS),
        # 标题下面的线、下划线
        f"{words(LEFT, 300, 'Heading')} {solid([305])}",
        f"{words(LEFT, 300, MANY)} {solid([301.5], LEFT, 380)}",
        # 脚注上面的线、表头上面的线：紧下面就是字
        f"{solid([600], LEFT, 200)} {words(LEFT, 611, MANY)}",
        # 页眉、页脚
        solid([40]) + solid([800]),
        # 分数线、粗条、白线、斜线、只有填充的色块
        solid([300], 100, 118),
        f"5 w {LEFT} 400 m {RIGHT} 400 l S",
        f"1 G 1 w {LEFT} 400 m {RIGHT} 400 l S",
        f"1 w {LEFT} 400 m {RIGHT} 440 l S",
        f"0.9 g {LEFT} 400 300 80 re f",
        # 条形码
        solid([300 + 1.8 * i for i in range(20)], 20, 60),
        # 目录里连到页码的点
        " ".join(words(LEFT, y, f"Chapter {'.' * 100} 12") for y in ROWS),
        # 点阵纸
        "1 J 1 w " + " ".join(f"{x} {y} m {x} {y} l" for x in range(20, 580, 14) for y in range(20, 820, 14)) + " S",
    ],
)
def test_other_lines_are_not_for_writing(tmp_path, content):
    assert rules(tmp_path, content) == []


def test_a_word_printed_at_the_start_of_the_first_rule_is_fine(tmp_path):
    [row] = rules(tmp_path, words(LEFT, ROWS[0] - 2, "Ans:"), solid(ROWS))
    assert len(row) - 2 == len(ROWS)


def test_a_drawing_with_too_many_lines_has_none(tmp_path, monkeypatch):
    from whiteboard import docworker, pagerules

    path = tmp_path / "a.pdf"
    path.write_bytes(page_pdf(solid(ROWS)))

    class Task:
        def at(self, page):
            pass

    assert docworker.page_marks(Task(), str(path), 0)["rules"]
    monkeypatch.setattr(pagerules, "MAX_SEGMENTS", 10)
    assert docworker.page_marks(Task(), str(path), 0)["rules"] == []
