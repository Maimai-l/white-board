"""图片、笔迹、文字的分组和锁定（docs/backlog/035-paste-image.md「分组和锁定」）。

像用户一样操作：在图上写字、点、拖、按按钮和菜单；看的是东西在屏幕上哪里、另一台设备上是不是一样。
"""

from __future__ import annotations

import pytest

pytest.importorskip("PIL.Image")

from picture_help import encoded, quarters  # noqa: E402

from e2e.support import (  # noqa: E402
    MENU,
    Touches,
    finger_drag,
    finger_hold,
    open_mac,
    open_pages,
    pencil_stroke,
    reload,
    view,
    wait_delivered,
    wait_strokes,
)
from e2e.test_mac_select import STRIP, TOOL, mouse_path  # noqa: E402
from e2e.test_picker import UNDO  # noqa: E402
from e2e.test_pictures import until  # noqa: E402
from e2e.test_place_pictures import BAR, FRAME, ITEM, choose, doc, drop, middle, paper, placed, same  # noqa: E402

pytestmark = pytest.mark.webkit

GROUP_FRAME = "#ui > .lasso-layer:not(.picture-layer) .selection-box"
GROUP_BAR = "#ui > .lasso-layer:not(.picture-layer) .selection-bar"
FLASH = "#ui > .lock-flash"
BUTTON = STRIP + ' button[aria-label="{}"]'


def ink_box(page, stroke):
    """一样东西的外框（窗口坐标）。"""
    return page.evaluate(
        """(id) => {
          const p = __t.strokeFields(id).p;
          const xs = p.filter((_, i) => i % 3 === 0), ys = p.filter((_, i) => i % 3 === 1);
          return [...__t.toWindow(Math.min(...xs), Math.min(...ys)), ...__t.toWindow(Math.max(...xs), Math.max(...ys))];
        }""",
        stroke,
    )


def newest(page, count):
    """第 ``count`` 样东西写好了，返回它的编号。"""
    wait_strokes(page, count)
    return page.evaluate("() => __t.strokes().at(-1).id")


def agree(pages, *strokes):
    """几台设备上这几样东西都一样，返回它们各自的字段。"""
    for page in pages:
        wait_delivered(page)
    read = "(ids) => ids.map((id) => { const { p, grp, lock } = __t.strokeFields(id); return JSON.stringify([p.map((v) => Math.round(v * 4)), grp, lock]); })"
    first, *rest = pages
    for other in rest:
        until(
            other, lambda other=other: other.evaluate(read, list(strokes)) == first.evaluate(read, list(strokes)), 5000
        )
    return [first.evaluate("(id) => __t.strokeFields(id)", one) for one in strokes]


def moved(before, after):
    return (after[0] - before[0], after[1] - before[1])


def wait_moved(page, stroke, before, by, slack=2):
    until(page, lambda: same(moved(before, ink_box(page, stroke)), by, slack), 5000)


def start(browser, server, note=True):
    """Mac 和 iPad 开着同一块白板，中间一张图片，左边一行原有的笔记。返回两个页面、图片和笔记。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    drop(mac, encoded(quarters()), 600, 380)
    picture = placed(mac)
    mac.wait_for_selector(FRAME, state="attached")
    placed(ipad)
    if not note:
        return mac, ipad, picture, None
    x0, y0, _, _ = ink_box(mac, picture)
    mac.keyboard.press("p")
    mouse_path(mac, [(x0 - 80, y0 + 40), (x0 - 20, y0 + 45)])
    old = newest(mac, 2)
    wait_strokes(ipad, 2)
    mac.click(TOOL.format("选择"))
    return mac, ipad, picture, old


def circle(page, picture, count, write):
    """在图片右半边圈一笔，返回编号。"""
    x0, y0, x1, y1 = ink_box(page, picture)
    cx, cy = x0 + (x1 - x0) * 0.75, (y0 + y1) / 2
    write(page, [(cx - 30, cy), (cx, cy - 25), (cx + 30, cy), (cx, cy + 25), (cx - 28, cy + 4)])
    return newest(page, count)


def pencil(page, points):
    page.click('#pk-host button[title="钢笔"]')
    pencil_stroke(page, points)
    page.wait_for_function("() => !__t.palmGuarded()")


def pen(page, points):
    page.keyboard.press("p")
    mouse_path(page, points)
    page.click(TOOL.format("选择"))


def tap(page, x, y):
    finger_hold(page, x, y, 60)


def test_ink_written_on_a_picture_goes_with_it(browser, server):
    """iPad 上在图上圈一笔，手指挪图片：圈跟着走，旁边原有的笔记不动，撤销一步都回去。Mac 上缩放、旋转也一起。"""
    mac, ipad, picture, old = start(browser, server)
    ring = circle(ipad, picture, 3, pencil)
    was, ring_was, old_was = (ink_box(ipad, one) for one in (picture, ring, old))
    tap(ipad, was[0] + 40, was[1] + 40)
    ipad.wait_for_selector(BAR, state="visible")
    finger_drag(ipad, (was[0] + 40, was[1] + 40), (was[0] + 40, was[1] + 130))
    until(ipad, lambda: ink_box(ipad, picture)[1] > was[1] + 60, 5000)
    by = moved(was, ink_box(ipad, picture))
    wait_moved(ipad, ring, ring_was, by)
    assert same(ink_box(ipad, old), old_was)
    agree((ipad, mac), picture, ring, old)
    ipad.click(UNDO)
    wait_moved(ipad, picture, was, (0, 0))
    assert same(ink_box(ipad, ring), ring_was)
    agree((ipad, mac), picture, ring, old)

    # Mac：点在圈上也是整组；拖右下角放大
    was, ring_was = ink_box(mac, picture), ink_box(mac, ring)
    mac.mouse.click(ring_was[0] + 1, (ring_was[1] + ring_was[3]) / 2)
    mac.wait_for_selector(BUTTON.format("取消分组"))
    mouse_path(mac, [(was[2], was[3]), (was[2] + 60, was[3] + 30)])
    until(mac, lambda: ink_box(mac, picture)[2] > was[2] + 40, 5000)
    now, ring_now = ink_box(mac, picture), ink_box(mac, ring)
    k = (now[2] - now[0]) / (was[2] - was[0])
    want = [now[i % 2] + (ring_was[i] - was[i % 2]) * k for i in range(4)]
    assert same(ring_now, want, 2)
    # 向右旋转：本来在右边正中的圈到了下边正中
    mac.click(BUTTON.format("向右旋转"))
    until(mac, lambda: mac.evaluate("(id) => __t.strokeFields(id).rot", picture) == 1, 5000)
    x0, y0, x1, y1 = ink_box(mac, picture)
    assert same(middle(ink_box(mac, ring)), ((x0 + x1) / 2, y0 + (y1 - y0) * 0.75), 6)
    # 拖边只裁图片，圈不动；复制出来的自成一组，删掉不碰原来的
    ring_now = ink_box(mac, ring)
    mouse_path(mac, [(x1, (y0 + y1) / 2), (x1 - 30, (y0 + y1) / 2)])
    until(mac, lambda: mac.evaluate("(id) => !!__t.strokeFields(id).crop", picture), 5000)
    assert same(ink_box(mac, ring), ring_now)
    mac.click(BUTTON.format("复制"))
    wait_strokes(mac, 5)
    mac.click(BUTTON.format("删除"))
    wait_strokes(mac, 3)
    agree((mac, ipad), picture, ring, old)


def test_a_picture_put_over_old_notes_leaves_them(browser, server):
    """把图片挪到旧笔记上放下，再挪开：旧笔记留在原地。"""
    mac, ipad, picture, old = start(browser, server)
    was = ink_box(mac, old)
    for dx in (-150, 250):
        cx, cy = middle(ink_box(mac, picture))
        mouse_path(mac, [(cx, cy + 40), (cx + dx, cy + 40)])
    assert same(ink_box(mac, old), was)
    assert "grp" not in agree((mac, ipad), picture, old)[1]


def test_ungrouping_and_grouping_with_a_caption(browser, server):
    """取消分组后挪图片，字留在原地，也不会再进组；图片和说明文字手动分组以后，两台上都一起挪。"""
    mac, ipad, picture, old = start(browser, server)
    ring = circle(mac, picture, 3, pen)
    box, ring_was = ink_box(mac, picture), ink_box(mac, ring)
    mac.mouse.click(box[0] + 40, box[1] + 20)
    mac.click(BUTTON.format("取消分组"))
    mac.wait_for_selector(BUTTON.format("取消分组"), state="detached")
    mouse_path(mac, [(box[0] + 40, box[1] + 20), (box[0] + 40, box[1] - 40)])
    until(mac, lambda: ink_box(mac, picture)[1] < box[1] - 30, 5000)
    assert same(ink_box(mac, ring), ring_was)

    # 图片下面写一行说明，圈住它和图片（不带那一圈），⌘G
    box = ink_box(mac, picture)
    mac.keyboard.press("t")
    mac.mouse.click(box[0] + 30, box[3] + 60)
    mac.wait_for_selector("#ui .text-editor")
    mac.keyboard.type("特征值")
    mac.keyboard.press("Escape")
    mac.wait_for_selector("#ui .text-editor", state="hidden")
    caption = newest(mac, 4)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(box[0] + 40, box[1] + 20)
    mac.keyboard.down("Shift")
    mac.mouse.click(*middle(ink_box(mac, caption)))
    mac.keyboard.up("Shift")
    mac.wait_for_selector(BUTTON.format("分组"))
    mac.keyboard.press("Control+g")
    mac.wait_for_selector(BUTTON.format("取消分组"))
    fields = agree((mac, ipad), picture, caption, ring)
    assert fields[0]["grp"] == fields[1]["grp"] and "grp" not in fields[2]

    # iPad：点说明文字就是整组，手指一起挪；更多里取消分组
    was, text_was = ink_box(ipad, picture), ink_box(ipad, caption)
    x, y = middle(text_was)
    tap(ipad, x, y)
    ipad.wait_for_selector(GROUP_BAR, state="visible")
    finger_drag(ipad, (x, y), (x - 40, y + 60))
    until(ipad, lambda: ink_box(ipad, caption)[1] > text_was[1] + 30, 5000)
    wait_moved(ipad, picture, was, moved(text_was, ink_box(ipad, caption)))
    agree((ipad, mac), picture, caption, ring)
    ipad.tap(f'{GROUP_BAR} button:has-text("更多")')
    choose(ipad, "取消分组")
    until(ipad, lambda: "grp" not in agree((ipad, mac), picture, caption)[0], 5000)


def test_a_locked_picture_is_like_print(browser, server):
    """锁定：闪一下；手指在图上拖是翻页，点不中；笔能写；长按解锁后又能挪。Mac 右键也能解锁，撤销能撤掉锁定。"""
    mac = doc(browser, server)
    ipad = open_pages(browser, server.port, picker=True)[1]
    drop(mac, encoded(quarters()), 600, 400)
    picture = placed(mac)
    placed(ipad)
    ring = circle(ipad, picture, 2, pencil)
    x, y = middle(ink_box(ipad, picture))
    tap(ipad, x, y)
    ipad.tap(f'{BAR} button:has-text("锁定")')
    ipad.wait_for_selector(FLASH, state="attached")
    ipad.wait_for_selector(FLASH, state="detached")
    assert [one.get("lock") for one in agree((ipad, mac), picture, ring)] == [1, 1]
    was, page_was = ink_box(ipad, picture), view(ipad)
    tap(ipad, x, y)
    with Touches(ipad) as hand:
        for i in range(13):
            hand.send([(x, y - i * 10)])
        ipad.wait_for_timeout(160)  # 松手前停一下，页面不接着滑：滑远了图片就出了屏幕
        hand.send([])
    ipad.wait_for_function("() => __t.viewStill()")
    assert view(ipad)[1] < page_was[1] - 60, "没有翻页"
    assert ipad.locator(BAR).is_hidden()
    by = moved(page_was, view(ipad))
    wait_moved(ipad, picture, was, by)
    # 笔照样写，写的进组
    more = circle(ipad, picture, 3, pencil)
    fields = agree((ipad, mac), picture, more)
    assert fields[0]["grp"] == fields[1]["grp"] and "lock" not in fields[1]
    # Mac：点不中；套索（在空白处拖）也圈不到
    box = ink_box(mac, picture)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(box[0] + 30, box[1] + 20)
    assert mac.locator(FRAME).count() == 0
    # iPad 长按解锁：整组选中，手指又能挪
    x, y = ink_box(ipad, picture)[0] + 40, ink_box(ipad, picture)[1] + 30
    finger_hold(ipad, x, y, 900)
    choose(ipad, "解锁")
    ipad.wait_for_selector(BAR, state="visible")
    was, ring_was = ink_box(ipad, picture), ink_box(ipad, ring)
    finger_drag(ipad, (x, y), (x, y + 60))
    until(ipad, lambda: ink_box(ipad, picture)[1] > was[1] + 30, 5000)
    wait_moved(ipad, ring, ring_was, moved(was, ink_box(ipad, picture)))
    agree((ipad, mac), picture, ring, more)
    # Mac：锁定，⌘Z 撤掉；再锁，右键解锁；刷新以后还锁着
    box = ink_box(mac, picture)
    spot = (box[0] + 30, box[1] + 20)
    mac.mouse.click(*spot)
    mac.click(BUTTON.format("锁定"))
    mac.wait_for_selector(FRAME, state="detached")
    mac.keyboard.press("Control+z")
    assert "lock" not in agree((mac, ipad), picture)[0]
    mac.mouse.click(*spot)
    mac.click(BUTTON.format("锁定"))
    wait_delivered(mac)
    reload(mac)
    placed(mac)
    box = ink_box(mac, picture)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(box[0] + 30, box[1] + 20, button="right")
    mac.click(ITEM.format("解锁"))
    mac.wait_for_selector(BUTTON.format("取消分组"))


def test_going_into_a_group_to_change_one_thing(browser, server):
    """Mac 上双击、iPad 上再点一下进到组里，只挪那一样，它还在组里；iPad 上第三下取消选中。"""
    mac, ipad, picture, _ = start(browser, server, note=False)
    ring = circle(mac, picture, 2, pen)
    was, ring_was = ink_box(mac, picture), ink_box(mac, ring)
    edge = (ring_was[0] + 1, middle(ring_was)[1] + 1)
    mac.mouse.dblclick(*edge)
    mac.wait_for_selector(GROUP_FRAME, state="attached")
    mouse_path(mac, [edge, (edge[0] - 40, edge[1] + 10)])
    until(mac, lambda: ink_box(mac, ring)[0] < ring_was[0] - 30, 5000)
    assert same(ink_box(mac, picture), was)
    fields = agree((mac, ipad), picture, ring)
    assert fields[0]["grp"] == fields[1]["grp"]

    x, y = ink_box(ipad, picture)[0] + 30, ink_box(ipad, picture)[1] + 20
    for name in ("取消分组", None):
        tap(ipad, x, y)
        ipad.wait_for_selector(BAR, state="visible")
        ipad.tap(f'{BAR} button:has-text("更多")')
        ipad.wait_for_selector(ITEM.format("剪切"))
        assert ipad.locator(ITEM.format("取消分组")).count() == (1 if name else 0)
        ipad.keyboard.press("Escape")
        ipad.wait_for_selector(MENU, state="detached")
        ipad.wait_for_timeout(450)  # 隔得比点两下久：很快再点一下是裁剪
    tap(ipad, x, y)
    ipad.wait_for_selector(BAR, state="hidden")


@pytest.mark.parametrize("what", ["取消分组", "挪了圈", "锁定"])
def test_another_device_changes_the_group_under_the_finger(browser, server, what):
    """手指拖着一组，Mac 上取消分组：接着拖，松手后各台一样。Mac 上挪了其中一笔、锁上了：这一下作废，谁也没被改回去。"""
    mac, ipad, picture, _ = start(browser, server, note=False)
    ring = circle(mac, picture, 2, pen)
    box = ink_box(mac, picture)
    ring_was = ink_box(mac, ring)
    if what == "挪了圈":
        edge = (ring_was[0] + 1, middle(ring_was)[1] + 1)
        mac.mouse.dblclick(*edge)
        mac.wait_for_selector(GROUP_FRAME, state="attached")
    else:
        mac.mouse.click(box[0] + 40, box[1] + 20)
        mac.wait_for_selector(BUTTON.format("取消分组"))
    agree((mac, ipad), picture, ring)
    was, touch_ring = ink_box(ipad, picture), ink_box(ipad, ring)
    x, y = was[0] + 40, was[1] + 20
    tap(ipad, x, y)
    ipad.wait_for_selector(BAR, state="visible")
    with Touches(ipad) as hand:
        for i in range(5):
            hand.send([(x, y + 12 * i)])
        until(ipad, lambda: ink_box(ipad, picture)[1] > was[1] + 20, 5000)
        if what == "挪了圈":
            mouse_path(mac, [edge, (edge[0] - 50, edge[1])])
            ipad.wait_for_function(
                "([id, x]) => __t.toWindow(...__t.strokeFields(id).p.slice(0, 2))[0] < x",
                arg=[ring, touch_ring[0] - 20],
            )
        else:
            mac.click(BUTTON.format(what))
            key, gone = ("grp", True) if what == "取消分组" else ("lock", False)
            ipad.wait_for_function("([id, key, gone]) => gone === !__t.strokeFields(id)[key]", arg=[picture, key, gone])
        hand.send([(x, y + 60)])
        hand.send([])
    fields = agree((ipad, mac), picture, ring)
    if what == "取消分组":
        assert "grp" not in fields[0] and "grp" not in fields[1]
        wait_moved(ipad, ring, touch_ring, moved(was, ink_box(ipad, picture)))
        assert ink_box(ipad, picture)[1] > was[1] + 40
    else:
        assert same(ink_box(ipad, picture), was)
        dx = moved(touch_ring, ink_box(ipad, ring))[0]
        assert dx < -20 if what == "挪了圈" else abs(dx) < 2


def test_a_group_survives_a_page_added_while_it_is_dragged(browser, server):
    """Mac 上拖着一组，另一台在前面插了一页：这一下作废，图片和字都在原来那一页的同一处，两台一样。"""
    mac = doc(browser, server)
    other = open_mac(browser, server.port)
    mac.bring_to_front()
    left, top, right, _ = paper(mac)
    drop(mac, encoded(quarters()), (left + right) / 2, top + 250)
    picture = placed(mac)
    ring = circle(mac, picture, 2, pen)
    before = agree((mac, other), picture, ring)
    box, ring_was = ink_box(mac, picture), ink_box(mac, ring)
    mac.mouse.click(box[0] + 40, box[1] + 20)
    mac.mouse.down()
    mac.mouse.move(box[0] + 90, box[1] + 60, steps=4)
    until(mac, lambda: ink_box(mac, picture)[0] > box[0] + 20, 5000)
    assert ink_box(mac, ring)[0] > ring_was[0] + 20
    other.bring_to_front()
    other.mouse.click((left + right) / 2, top + 60, button="right")
    other.click(ITEM.format("在前面插入空白页"))
    mac.wait_for_function("() => __t.sheets().length === 3")
    mac.bring_to_front()
    mac.mouse.move(box[0] + 120, box[1] + 90)
    mac.mouse.up()
    after = agree((mac, other), picture, ring)
    down = [now["p"][1] - was["p"][1] for was, now in zip(before, after)]
    side = [abs(now["p"][0] - was["p"][0]) for was, now in zip(before, after)]
    assert down[0] > 100 and abs(down[0] - down[1]) < 0.5 and max(side) < 0.5
