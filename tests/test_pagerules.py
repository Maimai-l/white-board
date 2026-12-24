"""从 PDF 页面里找答题横线（whiteboard/pagerules.py、docworker.page_marks）：哪些算，哪些不算。

页面上点一条线会怎样在 tests/e2e/test_text_on_lines.py。
"""

from __future__ import annotations

import pytest

from lined_pdf import GAP, HIGH, LEFT, RIGHT, ROWS, WIDE, dotted, full_stops, page_pdf, solid, underscores, words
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


@pytest.mark.parametrize(
    "left, right, want", [(-30, 700, [17.85, 577.15]), (0, WIDE, [17.85, 577.15]), (LEFT, 700, [LEFT, 577.15])]
)
def test_rules_stay_inside_the_paper(tmp_path, left, right, want):
    """横线伸到页面外、通到纸边：离纸边留页宽的 3%。"""
    [row] = rules(tmp_path, solid(ROWS, left, right))
    assert row[:2] == pytest.approx(want, abs=0.1) and len(row) - 2 == len(ROWS)


CHART = [300 + 30 * i for i in range(6)]
BARS = " ".join(f"0.2 0.4 0.8 rg {120 + 70 * i} {HIGH - 450} 30 {40 + 20 * i} re f" for i in range(5))


@pytest.mark.parametrize(
    "drawn",
    [
        " ".join(words(75, y + 3, str(100 - 20 * i), 8) for i, y in enumerate(CHART)),  # 左边的刻度
        " ".join(words(485, y + 3, "Label", 8) for y in CHART),  # 右边的
        BARS,
        f"0 0 1 RG 1 w 100 {HIGH - 440} m 200 {HIGH - 340} l 300 {HIGH - 400} l 470 {HIGH - 310} l S",  # 折线
        f"0.8 g 100 {HIGH - 450} m 200 {HIGH - 340} l 300 {HIGH - 400} l 470 {HIGH - 450} l f",  # 面积图
    ],
)
def test_grid_lines_of_a_chart_are_not_for_writing(tmp_path, drawn):
    assert rules(tmp_path, solid(CHART, 95, 480), drawn) == []


@pytest.mark.parametrize(
    "drawn",
    [
        " ".join(words(40, y - 1, str(i + 1)) for i, y in enumerate(ROWS)),  # 题号和横线一样高
        " ".join(words(RIGHT + 5, y - 1, "[1]") for y in ROWS),  # 分数
        f"0.95 g 40 {HIGH - 420} 500 220 re f",  # 底色
        f"0.5 G 1 w 40 {HIGH - 420} 500 220 re S",  # 外框
        # 圆角的外框
        f"0.5 G 1 w 40 {HIGH - 410} m 40 {HIGH - 210} l 40 {HIGH - 200} 40 {HIGH - 200} 50 {HIGH - 200} c "
        f"530 {HIGH - 200} l 540 {HIGH - 200} 540 {HIGH - 200} 540 {HIGH - 210} c 540 {HIGH - 410} l S",
        words(200, ROWS[2] - 3, "x"),  # 只有一条线上印了字
    ],
)
def test_answer_lines_with_things_around_them(tmp_path, drawn):
    under = f"{drawn} {solid(ROWS)}"
    assert sum(len(row) - 2 for row in rules(tmp_path, under)) >= len(ROWS) - 1


def page_with_words(tmp_path, content):
    path = tmp_path / "a.pdf"
    path.write_bytes(page_pdf(f"{words(LEFT, 180, 'Question')} {content}"))
    return path


def test_a_path_with_too_many_points_is_not_even_read(tmp_path, monkeypatch):
    """一条路径几百万个点：先数，太多就不读，字的位置照样给。"""
    from whiteboard import docworker, pagerules

    path = page_with_words(tmp_path, dotted(ROWS))  # 点线是一条路径
    assert docworker.page_marks(Task(), str(path), 0)["rules"]
    # 页上只有两个对象，点数在那条路径里：对象的个数没超，靠数路径的点数拦下
    monkeypatch.setattr(pagerules, "MAX_SEGMENTS", 10)
    read = []
    monkeypatch.setattr(docworker, "_read_path", lambda *_: read.append(1))
    marks = docworker.page_marks(Task(), str(path), 0)
    assert not read
    assert marks["rules"] == [] and len(marks["lines"]) == 1


@pytest.mark.parametrize("far", [True, False], ids=["页外", "页内"])
def test_tens_of_thousands_of_short_lines(tmp_path, far):
    """两万九千条短线：以前十秒做不完，连附近的字号也拿不到。页外的不影响页内的答题横线。"""
    start = 600 if far else 0
    many = " ".join(
        f"{start + (i % 20) * 27} {400 + (i // 20) * 0.7:.1f} m {start + (i % 20) * 27 + 25} {400 + (i // 20) * 0.7:.1f} l"
        for i in range(29000)
    )
    marks = docs.page_marks(page_with_words(tmp_path, f"{solid(ROWS)} 0.6 w {many} S"), 0)
    assert len(marks["lines"]) == 1
    if far:
        assert [len(row) - 2 for row in marks["rules"]] == [len(ROWS)]


def test_words_are_still_there_when_finding_lines_fails(tmp_path, monkeypatch, caplog):
    from whiteboard import docworker, pagerules

    monkeypatch.setattr(pagerules, "find", lambda *_: 1 / 0)
    marks = docworker.page_marks(Task(), str(page_with_words(tmp_path, solid(ROWS))), 0)
    assert marks["rules"] == [] and len(marks["lines"]) == 1
    assert "找不了横线" in caplog.text


class Task:
    def at(self, page):
        pass
