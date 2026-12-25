"""新旧截图的对比（tools/compare_screens.py）：变了的一处不漏，没变的不报，比不了的不当成没变。"""

import json

import pytest
from PIL import Image, ImageDraw

from tools import compare_screens


def screen(buttons=((20, 20), (200, 20)), panel=(300, 100), title="#202020", size=(640, 400)):
    picture = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(picture)
    for x, y in buttons:
        draw.rectangle((x, y, x + 60, y + 24), fill="#3366cc")
    draw.rectangle((*panel, panel[0] + 200, panel[1] + 150), fill="#eeeeee", outline="#999999")
    draw.rectangle((panel[0] + 10, panel[1] + 10, panel[0] + 90, panel[1] + 22), fill=title)
    return picture


@pytest.fixture
def run(tmp_path, capsys):
    def go(old, new):
        for name, pictures in (("old", old), ("new", new)):
            (tmp_path / name).mkdir()
            for stem, picture in pictures.items():
                picture.save(tmp_path / name / f"{stem}.png")
        code = compare_screens.main(tmp_path / "old", tmp_path / "new", tmp_path / "out")
        listed = tmp_path / "out" / "changes.json"
        return code, json.loads(listed.read_text("utf-8")) if listed.exists() else None, capsys.readouterr().out

    return go


def test_the_same_screens_have_no_changes(run):
    code, changes, said = run({"a": screen(), "b": screen(title="red")}, {"a": screen(), "b": screen(title="red")})
    assert (code, changes) == (0, [])
    assert "比了 2 张，0 处变化" in said


@pytest.mark.parametrize(
    "new",
    [
        {"buttons": ((20, 20), (200, 20), (400, 20))},
        {"buttons": ((20, 20),)},
        {"buttons": ((20, 20), (203, 20))},
        {"panel": (300, 120)},
        {"title": "#505050"},
    ],
    ids=["多一个按钮", "少一个按钮", "差 3 个点", "面板挪了", "换了颜色"],
)
def test_anything_different_is_reported_with_both_pictures(run, tmp_path, new):
    code, changes, _ = run({"a": screen()}, {"a": screen(**new)})
    assert code == 1
    # 挪了位置的，两头的边各算一处
    assert changes and all(one["screens"] == ["a"] for one in changes)
    assert (tmp_path / "out" / "sheet-1.png").exists()


def test_a_few_faint_pixels_are_not_a_change_but_a_faint_line_is(run):
    """圆角边上每次画都会有几个像素差一点；同样浅的一整条线是真的多了东西。"""
    few, line = screen(), screen()
    for x in range(5):
        few.putpixel((100 + 3 * x, 300), (236, 236, 236))
    ImageDraw.Draw(line).line((100, 300, 200, 300), fill=(236, 236, 236))
    code, changes, _ = run({"a": screen(), "b": screen()}, {"a": few, "b": line})
    assert code == 1 and [one["screens"] for one in changes] == [["b"]]


@pytest.mark.parametrize(
    ("moved", "paler", "reported"),
    [(0.25, 0, False), (0.5, 0, True), (1, 0, True), (0, 50, True)],
    ids=["挪四分之一个像素", "挪半个像素", "挪一个像素", "变浅"],
)
def test_a_character_drawn_a_quarter_pixel_off_is_not_a_change(run, moved, paler, reported):
    """同一个字浏览器有时画在差四分之一个像素的地方；真的挪了、变了颜色的还要报。"""
    # 画大再缩小：和字一样，边上是灰的
    big = Image.new("RGB", (400, 400), "#f7f7f9")
    ink = f"#{24 + paler:02x}{24 + paler:02x}{26 + paler:02x}"
    for box in ((60, 80, 330, 110), (60, 210, 330, 240), (180, 80, 210, 330)):
        at = [v + (moved * 20 if i % 2 == 0 else 0) for i, v in enumerate(box)]
        ImageDraw.Draw(big).rectangle(at, fill=ink)
    glyph = big.resize((20, 20), Image.BOX)
    plain = Image.new("RGB", (400, 400), "#f7f7f9")
    for box in ((60, 80, 330, 110), (60, 210, 330, 240), (180, 80, 210, 330)):
        ImageDraw.Draw(plain).rectangle(box, fill="#18181a")
    old, new = screen(), screen()
    old.paste(plain.resize((20, 20), Image.BOX), (300, 200))
    new.paste(glyph, (300, 200))
    code, _, _ = run({"a": old}, {"a": new})
    assert (code == 1) == reported


def test_one_plainly_different_pixel_is_a_change(run):
    dot = screen()
    dot.putpixel((100, 300), (0, 0, 0))
    code, changes, _ = run({"a": screen()}, {"a": dot})
    assert code == 1 and len(changes) == 1


def test_the_rounding_of_an_edge_is_not_a_change(run):
    softer = screen()
    softer.putpixel((20, 20), (0x33 + 9, 0x66, 0xCC))
    assert run({"a": screen()}, {"a": softer})[0] == 0


def test_one_change_on_many_screens_is_listed_once(run):
    old = {f"s{i}": screen(title="black" if i % 2 else "gray") for i in range(6)}
    new = {f"s{i}": screen(((20, 20), (206, 20)), title="black" if i % 2 else "gray") for i in range(6)}
    code, changes, _ = run(old, new)
    assert code == 1
    assert {len(one["screens"]) for one in changes} == {6}
    assert len(changes) <= 2, "按钮的左右两边"


def test_two_changes_on_one_screen_are_two(run):
    _, changes, _ = run({"a": screen()}, {"a": screen(((20, 26), (200, 20)), title="red")})
    assert len(changes) == 2


def test_screens_that_come_go_or_change_size_are_reported(run):
    code, changes, _ = run(
        {"a": screen(), "gone": screen(), "size": screen()},
        {"a": screen(), "came": screen(), "size": screen(size=(640, 420))},
    )
    assert code == 1
    assert {(one["what"], one["screens"][0]) for one in changes} == {
        ("多了一个界面", "came"),
        ("少了一个界面", "gone"),
        ("大小变了", "size"),
    }


def test_a_change_is_claimed_by_a_line_that_names_it_and_says_why():
    changes = [{"screens": ["mac-connect", "mac-min-connect"]}, {"screens": ["ipad-menu"]}]

    def left(text):
        return [one["screens"][0] for one in compare_screens.unclaimed(changes, text)]

    assert left("## 界面变化\n\n- `mac-*connect`：两行按钮对齐\n- `ipad-menu`：多了一项") == []
    assert left("- `mac-connect`、`mac-min-connect`：两行按钮对齐") == ["ipad-menu"]
    assert left("- `mac-connect`：只说了一张") == ["mac-connect", "ipad-menu"]
    assert left("- `mac-*`：\n- `ipad-menu`") == ["mac-connect", "ipad-menu"], "没写为什么的不算"
    assert left("正文里提到 mac-connect 和 ipad-menu") == ["mac-connect", "ipad-menu"]


def test_nothing_to_compare_is_not_the_same_as_no_change(run):
    code, changes, said = run({}, {"a": screen()})
    assert (code, changes) == (2, None)
    assert "没法比" in said
