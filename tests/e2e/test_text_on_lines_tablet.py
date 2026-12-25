"""iPad 上在答题横线上写字：每条线一个输入框（docs/backlog/024-form-field-detection.md）。

用户在自己的 iPad 上试过：整排横线只有一个输入框时，随手写常把字送进上一行。所以编辑时每条线一个，
存下来仍是一个文字框；改字、换行、选中、拷贝都照一整段来。和 Mac 一样的那些用例在 test_text_on_lines.py 里两边都跑。

随手写在这里用「没有按键就进来的字」代替（``insert_text``）：系统也是这样送的。
"""

from __future__ import annotations

import pytest

from e2e.screen import is_letter, shot
from e2e.support import LINE_END, LINE_START, draw, go_offline, go_online, open_pages, reload, wait_delivered
from e2e.test_text import EDITOR, texts, wait_text
from e2e.test_text_on_lines import (
    assert_on_lines,
    click_line,
    close,
    follow,
    open_paper,
    paper_on_mac,
    paper_on_tablet,
    paste,
    window,
    written,
)
from lined_pdf import FS, GAP, LEFT, RIGHT, ROWS

ImageChops = pytest.importorskip("PIL.ImageChops")
pytestmark = pytest.mark.webkit

SENTENCE = "SO WE CAN SAY THAT IN THIS CASE AS WELL THE SOLUTION OF THE SYSTEM IS THE SAME BECAUSE THE DETERMINANT IS"
UNDO = "ControlOrMeta+z"
# 焦点在的输入框里写着什么、在屏幕上的哪里
WRITING_IN = """() => {
  const { textContent } = document.activeElement;
  const { left, top } = document.activeElement.getBoundingClientRect();
  return [textContent, left, top];
}"""


@pytest.fixture
def pad(browser, server):
    return paper_on_tablet(browser, server)


def tap_line(page, row, x=300):
    """点一条线。编辑中点的是输入框，光标由浏览器放；没在编辑时点的是白板。"""
    page.mouse.click(*window(page, x, ROWS[row] - 6))
    page.wait_for_selector(EDITOR, state="visible")


def full_line(page):
    """正好放得下一行、再加一个 NONZERO 就放不下的一句话。各台机器的字体宽窄不同，写死一句的话有的机器上还差一截。"""
    line = page.evaluate(
        """async ({ words, size, wide }) => {
          const { TEXT_FONT } = await import(new URL('/inksync/text.js', location.href).href);
          const pen = document.createElement('canvas').getContext('2d');
          pen.font = `100px ${TEXT_FONT}`;
          const width = (list) => (pen.measureText(list.join(' ')).width * size) / 100;
          while (words.length && width(words) > wide - 1) words.shift();
          // 再短也还放不下 NONZERO 的话就短一点：一行越长，网页和画布算的宽度差得越多
          while (width([...words.slice(1), 'NONZERO']) > wide + 4) words.shift();
          return words.join(' ');
        }""",
        {"words": SENTENCE.split(), "size": FS, "wide": RIGHT - LEFT},
    )
    assert line and line != SENTENCE  # 整句都放得下的话，要换一句更长的
    return line


def rows_shown(page):
    """每条横线上面是哪个输入框，里面有什么字；没有输入框是 None。"""
    points = [window(page, 300, y - 8) for y in ROWS]
    return page.evaluate(
        """(points) => {
          const boxes = points.map(([x, y]) => document.elementFromPoint(x, y).closest('[contenteditable]'));
          return boxes.map((box, i) => (box && boxes.indexOf(box) === i ? box.textContent : null));
        }""",
        points,
    )


def saved(page):
    [box] = texts(page)
    return box["x"]


def test_each_line_has_its_own_input(pad):
    """点一条线以后，这一排的每条线上都是单独的输入框；写进哪一个，字就在哪条线上。存下来是一个文字框。"""
    draw(pad, [window(pad, 300, ROWS[1] - 6)])
    pad.wait_for_selector(EDITOR, state="visible")
    assert rows_shown(pad) == [""] * 8
    for row, word in ((1, "SECOND"), (6, "SEVENTH"), (3, "FOURTH")):
        tap_line(pad, row)
        pad.keyboard.insert_text(word)
    assert rows_shown(pad) == ["", "SECOND", "", "FOURTH", "", "", "SEVENTH", ""]
    assert_on_lines(written(pad), [ROWS[1], ROWS[3], ROWS[6]])
    close(pad)
    assert_on_lines(written(pad), [ROWS[1], ROWS[3], ROWS[6]])
    [box] = texts(pad)
    assert (box["x"], box["lh"]) == ("SECOND\n\nFOURTH\n\n\nSEVENTH", pytest.approx(GAP, abs=0.05))


def test_the_input_is_left_alone_while_the_pencil_writes(pad):
    """随手写写满一行：写的时候那个输入框里的字和位置都不动，停笔以后最后一个词才挪到下一条线，下面的答案不动。"""
    full = full_line(pad)
    tap_line(pad, 3)
    pad.keyboard.type("LAST")
    tap_line(pad, 0)
    pad.keyboard.insert_text(full)
    first = pad.evaluate(WRITING_IN)
    pad.keyboard.insert_text(" NONZERO")
    assert pad.evaluate(WRITING_IN) == [full + " NONZERO", *first[1:]]
    pad.wait_for_function("() => document.activeElement.textContent === 'NONZERO'")
    assert_on_lines(written(pad), [ROWS[0], ROWS[1], ROWS[3]])
    pad.keyboard.insert_text(" AND MORE")  # 光标跟着那个词，接着写
    close(pad)
    assert_on_lines(written(pad), [ROWS[0], ROWS[1], ROWS[3]])
    assert saved(pad) == f"{full} NONZERO AND MORE\n\nLAST"


def test_writing_shows_up_elsewhere_right_away(browser, server):
    """笔还没停，写进来的字别的设备上就看得到了（不用挪词的时候）。"""
    mac, pad = open_pages(browser, server.port)
    open_paper(mac)
    follow(pad)
    draw(pad, [window(pad, 300, ROWS[2] - 6)])
    pad.wait_for_selector(EDITOR, state="visible")
    for end in range(1, 40):  # 一直有字进来，笔一直没停
        pad.keyboard.insert_text(SENTENCE[end - 1])
        if texts(mac):
            break
        pad.wait_for_timeout(100)
    assert end < 39 and SENTENCE.startswith(saved(mac))


def test_writing_is_kept_when_the_page_goes_away(pad):
    """写满了、还没挪词，页面就没了：字一个不少。"""
    full = full_line(pad)
    tap_line(pad, 0)
    pad.keyboard.insert_text(f"{full} NONZERO")
    reload(pad)
    pad.wait_for_function("() => __t.texts().length === 1")
    assert saved(pad) == f"{full} NONZERO"


def test_words_move_down_and_back_up(pad):
    """在前面加字，后面的跟着往下挪；删掉又挪回来。"""
    full = full_line(pad)
    tap_line(pad, 1)
    pad.keyboard.type(f"{full} NONZERO")
    tap_line(pad, 1, LEFT + 1)
    pad.keyboard.press(LINE_START)
    pad.keyboard.type("AS IT IS KNOWN ")
    assert_on_lines(written(pad), ROWS[1:3])
    first, second = rows_shown(pad)[1:3]
    assert (
        first + second == f"AS IT IS KNOWN {full} NONZERO" and first[-1] == " " and len(second) > len("IS NONZERO") - 1
    )
    for _ in range(len("AS IT IS KNOWN ")):
        pad.keyboard.press("Backspace")
    assert rows_shown(pad)[1:3] == [f"{full} ", "NONZERO"]
    close(pad)
    assert saved(pad) == f"{full} NONZERO"


def test_backspace_at_the_start_joins_the_line_above(pad):
    """行首退格接到上一行，行尾往后删接下一行；空出来的线照样有输入框。"""
    tap_line(pad, 1)
    pad.keyboard.type("ONE")
    pad.keyboard.press("Enter")
    pad.keyboard.type("TWO")
    pad.keyboard.press("Enter")
    pad.keyboard.type("THREE")
    pad.keyboard.press(LINE_START)
    pad.keyboard.press("Backspace")
    pad.keyboard.type("+")
    assert rows_shown(pad) == ["", "ONE", "TWO+THREE", "", "", "", "", ""]
    tap_line(pad, 1)
    pad.keyboard.press(LINE_END)
    pad.keyboard.press("Delete")
    pad.keyboard.type("-")
    assert rows_shown(pad) == ["", "ONE-TWO+THREE", "", "", "", "", "", ""]
    for _ in range(4):
        pad.keyboard.press("Backspace")
    pad.keyboard.press("Backspace")  # 已经到头，再删就把上面的空线删了
    pad.keyboard.press(UNDO)
    close(pad)
    assert_on_lines(written(pad), [ROWS[1]])
    assert saved(pad) == "TWO+THREE"


def test_arrow_keys_cross_the_lines(pad):
    """左右键到了头就到上一行、下一行；上下键留在原来那一列，经过短的行也不跑。"""
    tap_line(pad, 0)
    pad.keyboard.type("AAAA")
    pad.keyboard.press("Enter")
    pad.keyboard.type("B")
    pad.keyboard.press("Enter")
    pad.keyboard.type("CCCC")
    pad.keyboard.press("ArrowUp")
    pad.keyboard.press("ArrowUp")
    pad.keyboard.type("1")  # 从第三行末尾上来，还在第四个字后面
    pad.keyboard.press("ArrowRight")
    pad.keyboard.type("2")
    pad.keyboard.press("ArrowLeft")
    pad.keyboard.press("ArrowLeft")
    pad.keyboard.type("3")
    for _ in range(3):
        pad.keyboard.press("ArrowDown")
    pad.keyboard.type("4")
    close(pad)
    assert saved(pad) == "AAAA13\n2B\nCCCC\n4"


def marked(page):
    """屏幕上哪几条线上有选中的底色：白纸上偏蓝的地方。"""
    found = []
    for row, y in enumerate(ROWS):
        image = shot(page, (*window(page, LEFT + 1, y - 18), *window(page, LEFT + 30, y - 2)))
        data = image.tobytes()
        blue = sum(b - r > 20 and b > 120 for r, b in zip(data[::3], data[2::3]))
        if blue > 0.2 * image.width * image.height:
            found.append(row)
    return found


@pytest.mark.parametrize("how", ["剪切", "打字", "粗体", "回车"])
def test_the_system_menu_selects_the_whole_answer(pad, how):
    """点了系统菜单里的「全选」：选中的是写着的几行，不是光标那一行；上面下面的空线不算。"""
    tap_line(pad, 2)
    pad.keyboard.type("ONE")
    pad.keyboard.press("Enter")
    pad.keyboard.type("TWO")
    pad.keyboard.press("Enter")
    pad.keyboard.press("Enter")
    pad.keyboard.type("FOUR")
    pad.wait_for_timeout(600)  # 和刚才的按键隔开：这一下不是键盘选的
    pad.evaluate("() => void document.execCommand('selectAll')")
    pad.wait_for_function("() => document.querySelectorAll('.text-lines i').length === 3")
    assert marked(pad) == [2, 3, 5]
    if how == "剪切":
        cut = pad.evaluate(
            """() => {
              const data = new DataTransfer();
              document.activeElement.dispatchEvent(
                new ClipboardEvent('cut', { clipboardData: data, bubbles: true, cancelable: true }));
              return data.getData('text/plain');
            }"""
        )
        assert cut == "ONE\nTWO\n\nFOUR"
        paste(pad, "1\n2")
        want = "1\n2"
    elif how == "打字":
        pad.keyboard.insert_text("NEW")
        want = "NEW"
    elif how == "回车":
        pad.keyboard.press("Enter")
        pad.keyboard.type("NEW")
        want = "NEW"
    else:
        pad.click("#ui .text-format .tf-bold")
        want = "ONE\nTWO\n\nFOUR"
    close(pad)
    [box] = texts(pad)
    assert box["x"] == want
    if how == "粗体":
        assert box["b"] == [0, len(want)]
        return
    assert_on_lines(written(pad), [ROWS[3]] if how == "回车" else ROWS[2:4] if how == "剪切" else [ROWS[2]])


def test_shift_and_the_arrow_keys_select_across_lines(pad):
    tap_line(pad, 1)
    pad.keyboard.type("ONE")
    pad.keyboard.press("Enter")
    pad.keyboard.type("TWO")
    pad.keyboard.press("Enter")
    pad.keyboard.type("THREE")
    pad.keyboard.press(LINE_START)
    pad.keyboard.press("Shift+ArrowLeft")
    pad.keyboard.press("Shift+ArrowLeft")
    pad.keyboard.type("X")  # 选中的是「O 换行」
    assert rows_shown(pad)[1:4] == ["ONE", "TWXTHREE", ""]
    pad.keyboard.press(LINE_START)
    pad.keyboard.press("ArrowRight")
    pad.keyboard.press("Shift+ArrowUp")
    pad.keyboard.press("Shift+ArrowRight")
    pad.keyboard.press("Backspace")
    close(pad)
    assert saved(pad) == "ONWXTHREE"


def three_lines(page):
    """前三条线上写好 ONE、TWO、THREE，光标在最后。"""
    tap_line(page, 0)
    page.keyboard.type("ONE")
    for word in ("TWO", "THREE"):
        page.keyboard.press("Enter")
        page.keyboard.type(word)


@pytest.mark.parametrize("how", ["End", "Home", "点一下", "触控板点一下", "笔点一下"])
def test_a_selection_across_lines_let_go(pad, how):
    """选中了几条线又取消，取消的地方光标本来就在那里：接着打字、退格只动光标旁边的，别的线上的字都在。"""
    three_lines(pad)
    row, want = 1, "ONE\nTWOX\nTHREE"
    if how == "触控板点一下":
        row, want = 0, "ONEX\nTWO\nTHREE"
        pad.mouse.move(*window(pad, 300, ROWS[2] - 6))
        pad.mouse.down()
        pad.mouse.move(*window(pad, 300, ROWS[0] - 6), steps=8)
        pad.mouse.up()
    else:
        pad.keyboard.press("Shift+ArrowUp")
        if how == "Home":  # 光标停在第二行开头
            want = "ONE\nXTWO\nTHREE"
            pad.keyboard.press(f"Shift+{LINE_START}")
    assert marked(pad), "先要真的选中了几条线"
    if how in ("End", "Home"):
        pad.keyboard.press(how)
    elif how == "笔点一下":
        draw(pad, [window(pad, 300, ROWS[row] - 6)])
    else:
        tap_line(pad, row)
    assert marked(pad) == []
    pad.keyboard.type("XY")
    pad.keyboard.press("Backspace")
    close(pad)
    assert saved(pad) == want


@pytest.mark.parametrize("key", ["PageDown", "PageUp", "Alt+ArrowUp"])
def test_keys_the_browser_handles_let_go_of_the_lines(pad, key):
    """外接键盘：选中了几条线，按翻页键、Option 加上下键，光标去哪由浏览器定，接着打字不会换掉那几条线。"""
    three_lines(pad)
    pad.keyboard.press("Shift+ArrowUp")
    assert marked(pad), "先要真的选中了几条线"
    pad.keyboard.press(key)
    assert marked(pad) == []
    pad.keyboard.type("X")
    close(pad)
    assert saved(pad).replace("X", "") == "ONE\nTWO\nTHREE"


def test_shift_and_end_keep_the_lines_selected(pad):
    """选中了几条线，Shift 加 Home、End 只挪末端，别的线照样选中。"""
    three_lines(pad)
    pad.keyboard.press(LINE_START)
    pad.keyboard.press("ArrowRight")
    pad.keyboard.press("ArrowRight")
    pad.keyboard.press("Shift+ArrowUp")  # 从 TH|REE 到 TW|O
    pad.keyboard.press(f"Shift+{LINE_START}")
    pad.keyboard.type("X")
    close(pad)
    assert saved(pad) == "ONE\nXREE"


# 系统菜单的「选择」选中光标旁边的那个词。等页面知道了再返回
SELECT_WORD = """() => new Promise((done) => {
  document.addEventListener('selectionchange', () => setTimeout(done), { once: true });
  getSelection().modify('extend', 'backward', 'word');
})"""


@pytest.mark.parametrize("then", ["打字", "全选再打字"])
def test_the_system_menu_selects_only_the_word(pad, then):
    """一条线上只有一个词，点系统菜单里的「选择」：只选中这个词；接着点「全选」才是整个答案。"""
    three_lines(pad)
    pad.wait_for_timeout(600)  # 和刚才的按键隔开：这一下不是键盘选的
    pad.evaluate(SELECT_WORD)
    assert marked(pad) == [2]
    if then == "全选再打字":
        pad.evaluate("() => void document.execCommand('selectAll')")
        pad.wait_for_function("() => document.querySelectorAll('.text-lines i').length === 2")
    pad.keyboard.insert_text("3")
    close(pad)
    assert saved(pad) == ("3" if then == "全选再打字" else "ONE\nTWO\n3")


@pytest.mark.parametrize("then", ["笔写", "键盘打字"])
@pytest.mark.parametrize("row", [3, 1], ids=["隔着空线", "紧接着"])
def test_two_lines_written_before_the_words_move(pad, row, then):
    """一条线写满多出一个词，马上到下面另一条线接着写：多出来的词用掉一条空线，别的字都在原来的线上。撤销一次只退后写的。"""
    full = full_line(pad)
    tap_line(pad, 6)
    pad.keyboard.type("LAST")
    tap_line(pad, 0)
    pad.keyboard.insert_text(f"{full} NONZERO")
    tap_line(pad, row)
    if then == "笔写":
        pad.keyboard.insert_text("NEXT")
        pad.wait_for_function(
            "() => [...document.querySelectorAll('.text-line')].some((one) => one.textContent === 'NONZERO')"
        )
    else:
        pad.keyboard.type("NEXT")
    # 紧接着的那条线让给了多出来的词，后写的到再下面一条
    assert_on_lines(written(pad), [ROWS[0], ROWS[1], ROWS[max(row, 2)], ROWS[6]])
    pad.keyboard.press(UNDO)
    close(pad)
    assert_on_lines(written(pad), [ROWS[0], ROWS[1], ROWS[6]])
    assert saved(pad) == f"{full} NONZERO\n\n\n\n\nLAST"


def test_a_line_break_inside_dictated_text(pad):
    """听写送进来的字里有换行：一行一条线。"""
    tap_line(pad, 1)
    pad.keyboard.insert_text("ONE\nTWO")
    assert rows_shown(pad)[1:4] == ["ONE", "TWO", ""]
    close(pad)
    assert saved(pad) == "ONE\nTWO"


def test_lines_below_another_box_are_not_covered(pad):
    """同一排下面写着别的文字框：输入框只到它上面为止，写多了往下推。"""
    tap_line(pad, 0)
    pad.keyboard.type("UP")
    close(pad)
    [box] = texts(pad)
    down = [value + (5 * GAP if i % 3 == 1 else 0) for i, value in enumerate(box["p"])]
    pad.evaluate(
        "(box) => __t.addStrokes([box])", {**box, "id": "below", "tool": "text", "w": 1, "p": down, "x": "BELOW"}
    )
    pad.wait_for_function("() => __t.texts().length === 2")
    tap_line(pad, 1)
    assert rows_shown(pad) == ["UP", "", "", "", "", None, None, None]
    pad.keyboard.type("A")
    for _ in range(3):
        pad.keyboard.press("Enter")
        pad.keyboard.type("A")
    pad.keyboard.press("Enter")
    pad.keyboard.type("LONG")
    close(pad)
    assert sorted(t["x"] for t in texts(pad)) == ["BELOW", "UP\nA\nA\nA\nA\nLONG"]


def test_a_change_from_elsewhere_waits_for_the_pencil(browser, server):
    """笔正在写时，合进来别的设备在同一条线上的改动：正在写的输入框先不动，停笔以后两边的都在。"""
    mac, pad = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[3])
    mac.keyboard.type("ABC")
    close(mac)
    wait_text(pad, "ABC")
    pad.wait_for_selector("#ui .text-lock", state="detached")
    follow(pad)
    pad.evaluate("() => __t.cutOff()")  # WebKit 里 set_offline 拦不住重新连上
    for page, key, letter in ((pad, LINE_END, "P"), (mac, LINE_START, "M")):
        page.bring_to_front()
        page.mouse.dblclick(*window(page, LEFT + 4, ROWS[3] - 4))
        page.wait_for_selector(EDITOR, state="visible")
        page.keyboard.press(key)
        page.keyboard.type(letter)
    close(mac)
    wait_delivered(mac)
    pad.bring_to_front()
    where = pad.evaluate(WRITING_IN)
    pad.keyboard.insert_text("E")
    pad.evaluate("() => { __t.reconnect(); }")
    for _ in range(60):  # 连上的过程里笔一直在写
        if pad.evaluate("() => __t.joined()"):
            break
        pad.keyboard.insert_text("E")
        pad.wait_for_timeout(200)
    pad.keyboard.insert_text("N")
    text, *at = pad.evaluate(WRITING_IN)
    assert at == where[1:] and text.startswith("ABCPE") and text.endswith("EN")
    for page in (mac, pad):
        page.wait_for_function("(want) => __t.texts()[0].x === want", arg="M" + text)


def test_editing_looks_the_same_as_the_finished_answer(pad):
    """编辑中和写完以后：字的位置、大小一样，也没有多出来的框线、底色。"""
    full = full_line(pad)
    pad.add_style_tag(content=".text-editor { caret-color: transparent !important; } .text-format { opacity: 0; }")
    tap_line(pad, 0)
    pad.keyboard.type(f"{full} NONZERO")
    pad.keyboard.press("Enter")
    pad.keyboard.press("ControlOrMeta+b")
    pad.keyboard.insert_text("行列式不为零")
    pad.keyboard.press("ControlOrMeta+b")
    pad.keyboard.type(" Typed quietly")
    pad.wait_for_function("() => __t.allSent()")
    area = (*window(pad, 40, ROWS[0] - 22), *window(pad, 540, ROWS[-1] + 12))
    typing, rows = shot(pad, area), written(pad)
    close(pad)
    done = shot(pad, area)
    assert written(pad) == [pytest.approx(row, abs=1.1) for row in rows]  # 一个屏幕像素是 0.5，Mac 上也差这么多
    # 两边的字用两种办法画（网页、画布），笔画边上的深浅差一点；没有字的地方一点都不差
    apart = ImageChops.difference(typing, done).convert("L")
    data = done.tobytes()
    letters = [is_letter(*data[i : i + 3]) for i in range(0, len(data), 3)]
    wide, high = done.size
    near = {
        (y + dy) * wide + x + dx
        for at, on in enumerate(letters)
        if on
        for y, x in [divmod(at, wide)]
        for dy in range(-3, 4)
        for dx in range(-3, 4)
    }
    stray = [divmod(at, wide) for at, value in enumerate(apart.tobytes()) if value > 24 and at not in near]
    assert not stray, stray[:20]


def test_the_box_is_the_same_as_one_typed_on_the_mac(browser, server):
    """同样的字，两台设备上打的存成一样的文字框。"""
    found = []
    for open_page in (paper_on_mac, paper_on_tablet):
        page = open_page(browser, server)
        full = full_line(page)
        click_line(page, ROWS[1])
        page.keyboard.type(f"{full} NONZERO")
        page.keyboard.press("Enter")
        page.keyboard.type("END")
        close(page)
        box = next(t for t in texts(page) if t["x"].endswith("END"))
        found.append({key: value for key, value in box.items() if key in ("x", "fs", "lh", "p", "br", "b", "color")})
        page.context.close()
    assert found[0] == found[1]


def test_undo_empties_the_line_the_caret_is_in(pad):
    """光标在这一行的粗体里，撤销把这一行清空：WebKit 报的光标还是清空以前的位置，照着找就出错，撤销只做了一半，没有发出去。"""
    errors = []
    pad.on("pageerror", lambda error: errors.append(str(error)))
    tap_line(pad, 2)
    pad.keyboard.type("AB")
    pad.keyboard.press("ControlOrMeta+b")
    pad.keyboard.type("CD")
    top = "() => (__t.texts()[0] || { p: [] }).p[1]"
    pad.wait_for_function(top)
    third = pad.evaluate(top)
    for key in ("ArrowUp", "Backspace", "ArrowDown", LINE_END):  # 去掉上面的空行，字上来一行
        pad.keyboard.press(key)
    assert rows_shown(pad)[:4] == ["", "ABCD", "", ""]
    pad.wait_for_function(f"(third) => ({top})() < third - 20", arg=third)
    pad.keyboard.press(UNDO)
    assert rows_shown(pad)[:4] == ["", "", "ABCD", ""] and errors == []
    pad.wait_for_function(f"(third) => Math.abs(({top})() - third) < 1", arg=third)


def test_the_letters_weigh_the_same_while_editing(pad):
    """界面的字是 500，画布上画的是 400：iPad 上编辑时比存下来的粗、宽，点一下「完成」字就缩一下。

    CI 机器的字体没有 500 这一档，截图看不出来，所以查样式。
    """
    tap_line(pad, 1)
    assert pad.evaluate("() => getComputedStyle(document.activeElement).fontWeight") == "400"
