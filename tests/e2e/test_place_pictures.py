"""把图片放到页上，再挪、缩放、裁剪、旋转（docs/backlog/035-paste-image.md 第 3 步）。

像用户一样操作：⌘V、拖文件、长按菜单、点、拖、按键；看的是屏幕上的像素、另一台设备、菜单和提示。
图片四角的颜色不同（tests/picture_help.py），挪了、裁了、转了都看得出来。
"""

from __future__ import annotations

import base64
import io

import pytest

pytest.importorskip("PIL.Image")
pdfium = pytest.importorskip("pypdfium2")

from PIL import Image, ImageChops  # noqa: E402
from picture_help import BLUE, GREEN, RED, YELLOW, encoded, near, quarters  # noqa: E402

from e2e.screen import count, settle, shot  # noqa: E402
from e2e.support import (  # noqa: E402
    ENGINE,
    MENU,
    finger_drag,
    finger_hold,
    go_offline,
    go_online,
    gone,
    open_gallery,
    open_mac,
    open_pages,
    open_touch,
    pencil_stroke,
    reload,
    touch_frames,
    wait_delivered,
    wait_strokes,
)
from e2e.test_doc_pages import DROP_FILE, drop_pdf, wait_doc  # noqa: E402
from e2e.test_lasso import LASSO_PK  # noqa: E402
from e2e.test_locked import damaged, serve_locked  # noqa: E402
from e2e.test_mac_select import STRIP, TOOL, mouse_path  # noqa: E402
from e2e.test_pictures import black, line, marker, shows, until, where  # noqa: E402

pytestmark = pytest.mark.webkit
real_clipboard = pytest.mark.skipif(ENGINE != "chromium", reason="只有 Chromium 能在测试里往系统剪贴板放图片")

FRAME = "#ui .picture-layer .selection-box"
DOTS = "#ui .picture-layer circle.selection-dot"
SIDES = "#ui .picture-layer .selection-side"
CROP = "#ui .crop-frame"
GUIDES = "#ui .picture-guides"
BAR = "#ui .picture-layer .selection-bar"
LABEL = f"{MENU} .menu-label"
ITEM = MENU + ' .menu-item:has(.menu-label:text-is("{}"))'
NOTICE = '.notice:not(.leaving):has-text("{}")'
PICTURE = "(n) => __t.pictures()[n].id"

COPY = """async (data) => {
  const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
  await navigator.clipboard.write([new ClipboardItem({ "image/png": new Blob([bytes], { type: "image/png" }) })]);
}"""


def copy_outside(page, body):
    """在别的应用里拷了一张图片：离开这个页面，系统剪贴板里换成它，再回来。"""
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.evaluate(COPY, base64.b64encode(body).decode())
    page.evaluate("() => dispatchEvent(new Event('blur'))")


def paste(page):
    """按 ⌘V。测试机是 Linux，浏览器自己的粘贴在 Ctrl 上。"""
    page.keyboard.press("Control+v")


def paste_event(page, body):
    """浏览器给页面的粘贴事件，带着一张图片（不能往系统剪贴板里放图片的地方用）。"""
    page.evaluate(
        """(data) => {
          const files = new DataTransfer();
          files.items.add(new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], "image.png", { type: "image/png" }));
          document.body.dispatchEvent(new ClipboardEvent("paste", { clipboardData: files, bubbles: true, cancelable: true }));
        }""",
        base64.b64encode(body).decode(),
    )


def drop(page, body, x, y, name="图.png", kind="image/png"):
    """把一个图片文件拖到窗口坐标 (x, y) 放下。"""
    script = DROP_FILE.replace("bubbles: true", f"bubbles: true, clientX: {x}, clientY: {y}")
    page.evaluate(script, [name, kind, base64.b64encode(body).decode()])


def placed(page, index=0):
    """第几张放上去的图片（从 0 数），返回编号。"""
    page.wait_for_function("(n) => __t.pictures().length > n", arg=index)
    return page.evaluate(PICTURE, index)


def doc(browser, server, pages=2):
    """Mac 上开着一份 ``pages`` 页的白讲义。"""
    mac = open_mac(browser, server.port)
    before = mac.evaluate("() => __t.board().id")
    drop_pdf(mac, "讲义.pdf", pages)
    if pages > 1:
        mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    mac.locator('.notice:has-text("正在导入")').wait_for(state="detached")
    return mac


def paper(page, number=1):
    """第 ``number`` 页在窗口上的 (左, 上, 右, 下)。"""
    return page.evaluate("(n) => __t.pageOnScreen(n)", number)


def picked(page, body=None, at=(700, 400)):
    """Mac 上拖进来一张 400×200 的，已经选中。返回编号和外框。"""
    drop(page, body or encoded(quarters()), *at)
    picture = placed(page)
    page.wait_for_selector(FRAME, state="attached")
    return picture, shows(page, picture)


def first_page(page, fmt):
    """导出讲义的第一页，返回图。"""
    origin, board = page.evaluate("() => [location.origin, __t.board().id]")
    options = {"format": fmt, "select": [0], **({"dpi": 144} if fmt == "png" else {})}
    answer = page.request.post(f"{origin}/api/export/{board}", data=options, headers={"Origin": origin})
    assert answer.ok, answer.text()
    if fmt == "pdf":
        return pdfium.PdfDocument(answer.body())[0].render(scale=2).to_pil().convert("RGB")
    return Image.open(io.BytesIO(answer.body())).convert("RGB")


def middle(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def same(a, b, slack=1.5):
    return all(abs(x - y) <= slack for x, y in zip(a, b))


def wait_box(page, picture, want, slack=1.5):
    return until(page, lambda: same(where(page, picture), want, slack), 5000)


def choose(page, label):
    """点开着的菜单里的一项。"""
    page.click(ITEM.format(label))


def pink(r, g, b):
    return r > 200 and g < 120 and 40 < b < 160


# ---------------------------------------------------------------- 放进来


@real_clipboard
def test_pasting_puts_the_picture_under_the_pointer_on_every_device(browser, make_server):
    """⌘V：贴在指针那里，选中，换成选择工具；iPad 上同一处也有；刷新、重启之后还在。"""
    server = make_server()
    mac = doc(browser, server)
    ipad = open_touch(browser, server.port, picker=True)
    mac.bring_to_front()
    mac.click('#toolbar [aria-label^="马克笔"]')
    copy_outside(mac, encoded(quarters(200, 100)))
    mac.mouse.move(700, 400)
    paste(mac)
    picture = placed(mac)
    box = shows(mac, picture)
    assert same(middle(box), (700, 400))
    assert mac.locator(FRAME).is_visible() and mac.locator(DOTS).count() == 4 and mac.locator(SIDES).count() == 4
    assert mac.locator(TOOL.format("选择")).get_attribute("aria-checked") == "true"
    assert mac.locator(f"{STRIP} button").evaluate_all("(all) => all.map((b) => b.ariaLabel)") == [
        "裁剪",
        "向右旋转",
        "复制",
        "删除",
    ]
    shows(ipad, picture)
    fields = "(id) => __t.strokeFields(id).p.map(Math.round)"
    assert ipad.evaluate(fields, picture) == mac.evaluate(fields, picture)

    wait_delivered(mac)
    reload(mac)
    shows(mac, picture)
    port = server.port
    server.save_now()
    server.stop()
    make_server(port=port)
    shows(open_mac(browser, port), picture)


@real_clipboard
def test_pasting_with_the_pointer_beside_the_page(browser, server):
    """指针不在页上：贴在看得见的那一页，看得见的部分的正中。"""
    mac = doc(browser, server)
    mac.keyboard.press("Meta+0")
    mac.evaluate("() => { const [x, y] = __t.toBoard(600, 425); __t.lookAt(x, y, 0.8); }")
    left, _, right, _ = paper(mac)
    assert left > 100, "页面两边要露出空的地方"
    copy_outside(mac, encoded(quarters(200, 100)))
    mac.mouse.move(40, 700)
    paste(mac)
    x, y = middle(shows(mac, placed(mac)))
    assert abs(x - (left + right) / 2) < 2
    assert 300 < y < 550


@real_clipboard
def test_the_newest_copy_is_pasted(browser, server):
    """页面里拷的和系统剪贴板里的，哪个新贴哪个。"""
    mac = open_mac(browser, server.port)
    mouse_path(mac, [(300, 300), (400, 330)])
    mac.click(TOOL.format("选择"))
    copy_outside(mac, encoded(quarters()))
    mac.mouse.move(800, 500)
    paste(mac)
    picture = placed(mac)
    shows(mac, picture)
    # 拷那一笔：之后贴的是它，不是还留在系统剪贴板里的图片
    mac.mouse.click(350, 315)
    mac.keyboard.press("Control+c")
    mac.mouse.move(600, 650)
    paste(mac)
    wait_strokes(mac, 3)
    # 离开再回来，系统剪贴板里还是贴过的那一张：仍然贴那一笔
    mac.evaluate("() => dispatchEvent(new Event('blur'))")
    paste(mac)
    wait_strokes(mac, 4)
    assert mac.evaluate("() => __t.pictures().length") == 1
    # 在别处又拷了一张：贴新的图片
    copy_outside(mac, encoded(quarters(100, 100)))
    paste(mac)
    placed(mac, 1)


def test_dropping_picture_files_on_the_page(browser, server):
    """拖图片文件到页上：放在松手的地方，不新建白板；拖着的时候说会放到白板上。两张一起放，错开。"""
    mac = doc(browser, server)
    board = mac.evaluate("() => __t.board().id")
    mac.evaluate(
        """() => {
          const data = new DataTransfer();
          data.items.add(new File([new Uint8Array(9)], "图.png", { type: "image/png" }));
          dispatchEvent(new DragEvent("dragover", { dataTransfer: data, bubbles: true, cancelable: true }));
        }"""
    )
    assert "放到白板上" in mac.locator(".drop-zone").inner_text()
    drop(mac, encoded(quarters(200, 100)), 600, 300)
    first = shows(mac, placed(mac))
    assert same(middle(first), (600, 300))
    drop(mac, encoded(quarters(200, 100)), 600, 300)
    second = where(mac, placed(mac, 1))
    assert second[0] - first[0] > 10 and second[1] - first[1] > 10
    assert mac.evaluate("() => __t.board().id") == board
    assert mac.locator(".drop-zone").count() == 0


def test_a_dropped_pdf_still_makes_a_new_board(browser, server):
    mac = doc(browser, server)
    before = mac.evaluate("() => __t.board().id")
    drop_pdf(mac, "另一份.pdf", 1)
    wait_doc(mac, before)


def test_large_and_long_pictures_fit_the_page(browser, server):
    """宽的缩到页宽的六成；一屏装不下的长截图缩到一页高，整张在页里。"""
    mac = doc(browser, server)
    mac.keyboard.press("Meta+0")
    left, top, right, bottom = paper(mac)
    drop(mac, encoded(quarters(3000, 1500)), 600, 400)
    x0, _, x1, _ = where(mac, placed(mac))
    assert abs((x1 - x0) - 0.6 * (right - left)) < 2
    drop(mac, encoded(quarters(600, 6000)), 600, 400)
    _, y0, _, y1 = where(mac, placed(mac, 1))
    left, top, right, bottom = paper(mac)
    assert abs(y0 - top) < 2 and abs(y1 - bottom) < 2


def test_a_file_that_is_not_a_picture_says_so(browser, server):
    mac = open_mac(browser, server.port)
    drop(mac, b"not a picture", 600, 400, name="坏的.png")
    mac.wait_for_selector(".notice:not(.leaving)")
    wait_strokes(mac, 0)


def test_pasting_offline_shows_the_picture_at_once(browser, server):
    """断线时放图：马上看得到，连上以后另一台也有。"""
    mac, ipad = open_pages(browser, server.port)
    go_offline(mac)
    picture, _ = picked(mac)
    wait_strokes(ipad, 0)
    go_online(mac)
    ipad.wait_for_function("(id) => __t.strokeFields(id)", arg=picture)
    shows(ipad, picture)


def test_a_picture_the_server_refuses_goes_away(browser, server):
    """放上去以后服务端才说不收：写明原因，灰框不留在板上。"""
    mac = open_mac(browser, server.port)
    mac.route(
        "**/api/pictures?*",
        lambda route: route.fulfill(status=422, body="无法读取这张图片"),
    )
    drop(mac, encoded(quarters()), 600, 400)
    mac.wait_for_selector(NOTICE.format("无法读取这张图片"))
    wait_strokes(mac, 0)
    assert mac.locator(FRAME).count() == 0 or not mac.locator(FRAME).is_visible()


def test_a_device_that_cannot_keep_the_file_says_so(browser, server):
    """断线时放图，而这台设备存不下文件：刷新就没了，要说一声。"""
    mac = open_mac(browser, server.port)
    go_offline(mac)
    mac.evaluate(
        "() => { IDBObjectStore.prototype.put = () => { throw new DOMException('full', 'QuotaExceededError'); }; }"
    )
    drop(mac, encoded(quarters()), 600, 400)
    mac.wait_for_selector(NOTICE.format("这台设备存不下这张图片"))


def test_a_read_only_board_takes_no_pictures(browser, make_server):
    """只读的白板：长按没有粘贴、插入图片…；⌘V 说一声，什么也不放。"""
    server, _path = serve_locked(make_server, damaged)
    mac, ipad = open_pages(browser, server.port, picker=True)
    for page in (mac, ipad):
        page.click('.dialog.locked button[title="保持只读"]')
        gone(page, ".dialog.locked")
    finger_hold(ipad, 420, 300, 900)
    settle(ipad)
    assert "插入图片…" not in ipad.locator(LABEL).all_inner_texts()
    mac.bring_to_front()
    paste_event(mac, encoded(quarters()))
    mac.wait_for_selector(NOTICE.format("白板是只读的"))
    assert mac.evaluate("() => __t.pictures().length") == 0


# ---------------------------------------------------------------- 缩放、裁剪、撤销


def test_a_corner_keeps_the_shape_and_each_step_undoes(browser, server):
    mac, ipad = open_pages(browser, server.port)
    picture, box = picked(mac)
    x0, y0, x1, y1 = box
    mouse_path(mac, [(x1, y1), (x1 - 120, y1 - 10), (x1 - 160, y1 - 20)])
    small = shows(mac, picture)
    assert small[2] - small[0] < x1 - x0 - 60
    assert abs((small[2] - small[0]) - 2 * (small[3] - small[1])) < 1
    assert same(small[:2], box[:2]), "对面的角不动"
    shows(ipad, picture)
    assert same(where(ipad, picture)[2:], small[2:], 30)
    mac.keyboard.press("Meta+z")
    wait_box(mac, picture, box)
    assert mac.locator(FRAME).is_visible(), "撤销以后还选着它"


def test_dragging_an_edge_crops_and_dragging_back_brings_it_all_back(browser, server):
    """往里拖裁掉这一边，再拖回来画面一样；再往外拖，露完了就放大填满，不变形。"""
    mac = open_mac(browser, server.port)
    picture, box = picked(mac)
    x0, y0, x1, y1 = box
    whole = (x0 - 30, y0 - 30, x1 + 30, y1 + 30)
    before = shot(mac, whole)
    cy = (y0 + y1) / 2
    mouse_path(mac, [(x1, cy), (x1 - 100, cy), (x1 - 220, cy)])
    cropped = shows(mac, picture, (RED, RED, BLUE, BLUE))
    assert abs(cropped[2] - (x1 - 220)) < 2 and same(cropped[:2], box[:2])
    # 按着不放时，裁掉的部分是淡的
    mac.mouse.move(cropped[2], cy)
    mac.mouse.down()
    mac.mouse.move(cropped[2] + 20, cy, steps=4)
    faint = shot(mac, (x0, y0, x1, y1)).getpixel((round(x1 - x0) - 20, 20))
    assert not near(faint, GREEN) and faint[1] > faint[0] + 20, f"裁掉的绿色没有淡淡地显示：{faint}"
    mac.mouse.move(x1, cy, steps=4)
    mac.mouse.up()
    wait_box(mac, picture, box, 0.6)
    mac.mouse.move(100, 700)
    assert ImageChops.difference(shot(mac, whole), before).getbbox() is None
    # 往外：四个角还是四种颜色，高不变，宽了
    mouse_path(mac, [(x1, cy), (x1 + 60, cy), (x1 + 100, cy)])
    wide = where(mac, picture)
    assert abs(wide[2] - (x1 + 100)) < 2 and abs((wide[3] - wide[1]) - (y1 - y0)) < 1
    for want in (box, cropped, box):
        mac.keyboard.press("Meta+z")
        wait_box(mac, picture, want)


def test_cropping_with_a_double_click(browser, server):
    """双击进裁剪：拖框、挪里面的图；回车完成，记成一步；Esc 不裁了。"""
    mac, ipad = open_pages(browser, server.port)
    picture, box = picked(mac)
    x0, y0, x1, y1 = box
    mac.mouse.dblclick(x0 + 60, y0 + 40)
    mac.wait_for_selector(CROP, state="attached")
    assert mac.locator(f"{STRIP} button").all_inner_texts() == ["取消", "完成"]
    # 右下角拖到正中：剩下左上的红色；再把里面的图往左上拖半张：露出黄色
    mouse_path(mac, [(x1, y1), (x1 - 100, y1 - 50), middle(box)])
    shows(mac, picture, (RED,) * 4)
    mouse_path(mac, [(x0 + 100, y0 + 50), (x0, y0), (x0 - 160, y0 - 70)])
    shows(mac, picture, (YELLOW,) * 4)
    assert ipad.evaluate("(id) => !__t.strokeFields(id).crop", picture), "没裁好之前不发给别的设备"
    mac.keyboard.press("Enter")
    mac.wait_for_selector(CROP, state="detached")
    cropped = shows(ipad, picture, (YELLOW,) * 4)
    assert cropped
    mac.keyboard.press("Meta+z")
    shows(mac, picture)
    wait_box(mac, picture, box)
    # 不裁了
    mac.mouse.dblclick(x0 + 60, y0 + 40)
    mac.wait_for_selector(CROP, state="attached")
    mouse_path(mac, [(x0, (y0 + y1) / 2), (x0 + 200, (y0 + y1) / 2)])
    mac.keyboard.press("Escape")
    mac.wait_for_selector(CROP, state="detached")
    shows(mac, picture)
    wait_box(mac, picture, box)


@pytest.mark.parametrize("how", ["完成", "点外面", "换工具"])
def test_ways_to_finish_a_crop(browser, server, how):
    mac = open_mac(browser, server.port)
    picture, (x0, y0, x1, y1) = picked(mac)
    mac.click(f'{STRIP} button[aria-label="裁剪"]')
    mouse_path(mac, [(x1, (y0 + y1) / 2), (x0 + 180, (y0 + y1) / 2)])
    if how == "完成":
        mac.click(f'{STRIP} button:text-is("完成")')
    elif how == "点外面":
        mac.mouse.click(x1 + 100, y1 + 100)
    else:
        mac.click(TOOL.format("文字"))
    mac.wait_for_selector(CROP, state="detached")
    left, _, right, _ = shows(mac, picture, (RED, RED, BLUE, BLUE))
    assert abs(left - x0) < 2 and abs(right - (x0 + 180)) < 2


def test_the_undo_button_leaves_the_crop_first(browser, server):
    mac = open_mac(browser, server.port)
    picture, box = picked(mac)
    mac.click(f'{STRIP} button[aria-label="裁剪"]')
    mouse_path(mac, [(box[2], middle(box)[1]), middle(box)])
    mac.click('button[aria-label="撤销"]')
    mac.wait_for_selector(CROP, state="detached")
    wait_box(mac, picture, box)
    assert mac.evaluate("() => __t.pictures().length") == 1


# ---------------------------------------------------------------- 挪动、对齐、页边


def test_dragging_catches_the_middle_of_the_page(browser, server):
    """靠近页面中线吸住、出一条线；按住 ⌘ 不吸；松手线没了。拖着的时候没有把手。"""
    mac = doc(browser, server)
    left, _, right, _ = paper(mac)
    center = (left + right) / 2
    picture, box = picked(mac, encoded(quarters(200, 100)), at=(center + 150, 400))
    cx, cy = middle(box)
    mac.mouse.move(cx, cy)
    mac.mouse.down()
    mac.mouse.move(center + 40, cy + 90, steps=5)
    mac.mouse.move(center + 4, cy + 90, steps=5)
    settle(mac)
    held = where(mac, picture)
    assert abs(middle(held)[0] - center) < 0.6
    assert mac.locator(DOTS).count() == 0 and mac.locator(SIDES).count() == 0
    column = (center - 3, held[3] + 40, center + 3, held[3] + 60)
    assert count(shot(mac, column), pink) >= 20, "没有对齐的线"
    mac.keyboard.down("Meta")
    mac.mouse.move(center + 5, cy + 90)
    settle(mac)
    assert abs(middle(where(mac, picture))[0] - (center + 5)) < 0.6
    assert count(shot(mac, column), pink) == 0
    mac.keyboard.up("Meta")
    mac.mouse.move(center + 4, cy + 90)
    mac.mouse.up()
    assert abs(middle(where(mac, picture))[0] - center) < 0.6
    assert count(shot(mac, column), pink) == 0
    mac.keyboard.press("Meta+z")
    wait_box(mac, picture, box)


def test_dragging_lines_up_with_another_picture(browser, server):
    mac = open_mac(browser, server.port)
    first, box = picked(mac, encoded(quarters(200, 100)), at=(400, 300))
    drop(mac, encoded(quarters(100, 100)), 700, 560)
    second = placed(mac, 1)
    at = where(mac, second)
    cx, cy = middle(at)
    # 左边差 4 点就和上面那张的左边对齐
    mouse_path(mac, [(cx, cy), (cx - 100, cy), (cx - (at[0] - box[0]) + 4, cy)])
    assert abs(where(mac, second)[0] - box[0]) < 0.6


def test_a_picture_past_the_edge_of_the_page(browser, server):
    """拖出页边：拖着时外面那截是淡的，松手以后只显示页里的；中心出不去；导出也没有外面那截。"""
    mac = doc(browser, server)
    mac.evaluate("() => { const [x, y] = __t.toBoard(600, 425); __t.lookAt(x, y, 0.8); }")
    left = paper(mac)[0]
    picture, box = picked(mac, encoded(quarters(200, 100)), at=(600, 400))
    cx, cy = middle(box)
    mac.mouse.move(cx, cy)
    mac.mouse.down()
    mac.mouse.move(left + 60, cy, steps=5)
    mac.mouse.move(left - 90, cy, steps=5)
    settle(mac)
    x0, y0, x1, y1 = where(mac, picture)
    assert abs((x0 + x1) / 2 - left) < 1, "中心停在页边上"
    outside = (round(x0 + 10), round(y0 + 10))
    faint = shot(mac).getpixel(outside)
    assert not near(faint, RED) and faint[0] > faint[1] + 15, f"页外的部分没有淡淡地显示：{faint}"
    mac.mouse.up()
    settle(mac)
    after = shot(mac)
    assert after.getpixel(outside)[0] - after.getpixel(outside)[1] < 5, "松手以后页外还看得见"
    assert near(after.getpixel((round(x1 - 10), round(y0 + 10))), GREEN)
    assert same(where(mac, picture), (x0, y0, x1, y1), 0.6)
    # 伸在外面、看不见的那截点不中
    mac.mouse.click(x1 + 60, y1 + 60)
    mac.wait_for_function(f"() => !document.querySelector('{FRAME}')?.getBoundingClientRect().width")
    mac.mouse.click(*outside)
    assert mac.locator(STRIP).is_hidden() or "向右旋转" not in mac.locator(STRIP).inner_html()


def test_dragging_a_picture_to_the_next_page(browser, server):
    """拖过页缝：整张归下一页，只在那一页上显示。"""
    mac = doc(browser, server)
    mac.evaluate("() => __t.lookAt(...__t.betweenPages(1), 1)")
    bottom, top = paper(mac, 1)[3], paper(mac, 2)[1]
    picture, box = picked(mac, encoded(quarters(200, 100)), at=(600, 300))
    cx, cy = middle(box)
    assert box[3] <= bottom + 1
    mouse_path(mac, [(cx, cy), (cx + 40, cy + 60), (cx + 40, top + 20)])
    x0, y0, x1, y1 = where(mac, picture)
    assert abs((y0 + y1) / 2 - (top + 20)) < 1.5
    image = shot(mac)
    assert near(image.getpixel((round(x1 - 10), round(y1 - 10))), YELLOW), "下一页上没有画出来"
    assert not near(image.getpixel((round(x1 - 10), round(bottom - 5))), GREEN), "上一页上还画着"


def test_what_is_cropped_or_off_the_page_is_not_exported(browser, server):
    """裁一边、伸出页边、在上面写字：导出的 PNG 和屏幕一样，字在图上面。"""
    mac = doc(browser, server)
    mac.evaluate("() => { const [x, y] = __t.toBoard(600, 425); __t.lookAt(x, y, 0.8); }")
    left = paper(mac)[0]
    picture, (x0, y0, x1, y1) = picked(mac)
    cy = (y0 + y1) / 2
    mouse_path(mac, [(x1, cy), ((x0 + x1) / 2 - 20, cy)])
    x0, y0, x1, y1 = shows(mac, picture, (RED, RED, BLUE, BLUE))
    mouse_path(mac, [((x0 + x1) / 2, cy), (left + 60, cy), (left + 10, cy)])
    marker(mac)
    line(mac, cy - 30, left + 20, left + 60)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(1100, 700)
    wait_delivered(mac)
    x0, y0, x1, y1 = where(mac, picture)
    page = paper(mac)
    points = {"页里": (x1 - 8, y1 - 10), "字": (left + 40, cy - 30), "裁掉的": (x1 + 20, y0 + 10)}
    screen = shot(mac)
    for fmt in ("png", "pdf"):
        image = first_page(mac, fmt)
        k = image.width / (page[2] - page[0])
        for name, (x, y) in points.items():
            seen = image.getpixel((round((x - page[0]) * k), round((y - page[1]) * k)))
            there = screen.getpixel((round(x), round(y)))
            assert near(seen, there), f"{fmt} {name}：导出 {seen}，屏幕 {there}"
    assert near(there, (255, 255, 255)) and black(*screen.getpixel((round(left + 40), round(cy - 30))))
    assert screen.getpixel((round(left - 12), round(y1 - 10)))[2] < 240, "伸出页边的部分还画着"


# ---------------------------------------------------------------- 旋转、剪贴板、删除


def test_turning_copying_and_deleting_from_the_strip(browser, server):
    mac, ipad = open_pages(browser, server.port)
    picture, box = picked(mac)
    mac.click(f'{STRIP} button[aria-label="向右旋转"]')
    turned = shows(ipad, picture, (BLUE, RED, YELLOW, GREEN))
    assert abs((turned[3] - turned[1]) - 2 * (turned[2] - turned[0])) < 1
    assert same(middle(where(mac, picture)), middle(box))
    mac.click(f'{STRIP} button[aria-label="复制"]')
    wait_strokes(ipad, 2)
    copy = placed(mac, 1)
    assert where(mac, copy)[0] > where(mac, picture)[0]
    mac.click(f'{STRIP} button[aria-label="删除"]')
    wait_strokes(ipad, 1)
    assert ipad.evaluate("(id) => !!__t.strokeFields(id)", picture), "删的是刚复制出来、选着的那张"
    mac.keyboard.press("Meta+z")
    wait_strokes(ipad, 2)


def test_keys_and_the_right_click_menu(browser, server):
    """⌘X 剪走、⌘V 贴在指针那里；右键菜单里的每一项。"""
    mac = open_mac(browser, server.port)
    _, box = picked(mac)
    mac.keyboard.press("Meta+x")
    wait_strokes(mac, 0)
    mac.mouse.move(500, 600)
    mac.keyboard.press("Meta+v")
    wait_strokes(mac, 1)
    picture = placed(mac)
    assert same(middle(shows(mac, picture)), (500, 600))
    mac.keyboard.press("Escape")
    mac.mouse.click(500, 600, button="right")
    mac.wait_for_selector(MENU)
    assert mac.locator(LABEL).all_inner_texts() == ["裁剪", "向右旋转", "剪切", "拷贝", "复制", "删除", "粘贴"]
    choose(mac, "向右旋转")
    shows(mac, picture, (BLUE, RED, YELLOW, GREEN))
    mac.mouse.click(500, 600, button="right")
    choose(mac, "裁剪")
    mac.wait_for_selector(CROP, state="attached")
    mac.keyboard.press("Backspace")  # 裁剪时不会把整张删掉
    mac.keyboard.press("Escape")
    mac.wait_for_selector(CROP, state="detached")
    mac.keyboard.press("Backspace")
    wait_strokes(mac, 0)


def test_ink_and_text_on_a_picture_are_picked_first(browser, server):
    """点在写在图片上的字上选中的是字；点空的地方才是图片。圈到两样的归选区，不是单独的图片。"""
    mac = open_mac(browser, server.port)
    picked(mac)
    marker(mac)
    line(mac, 380, 650, 750)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(700, 380)
    mac.wait_for_function(f"() => document.querySelector('{STRIP}').innerText.includes('已选 1 项')")
    mac.mouse.click(700, 440)
    mac.wait_for_selector(f'{STRIP} button[aria-label="向右旋转"]')
    mac.keyboard.down("Shift")
    mac.mouse.click(700, 380)
    mac.keyboard.up("Shift")
    mac.wait_for_function(f"() => document.querySelector('{STRIP}').innerText.includes('已选 2 项')")
    assert not mac.locator(FRAME).is_visible()
    mac.mouse.click(200, 700)
    assert mac.locator(STRIP).is_hidden() or not mac.locator(STRIP).inner_text()


def test_the_eraser_leaves_pictures_alone(browser, server):
    mac = open_mac(browser, server.port)
    picture, box = picked(mac)
    marker(mac)
    line(mac, 380, 650, 750)
    mac.click('#toolbar [aria-label^="橡皮"]')
    mouse_path(mac, [(700, 340), (700, 460)], steps=20)
    wait_strokes(mac, 1)
    shows(mac, picture)


def test_another_device_changing_the_picture_being_cropped(browser, server):
    """一台裁到一半，另一台把它转了：裁剪收起来，以别人改的为准，两台最后一样。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    picture, box = picked(mac)
    shows(ipad, picture)
    mac.bring_to_front()
    mac.click(f'{STRIP} button[aria-label="裁剪"]')
    mouse_path(mac, [(box[2], middle(box)[1]), middle(box)])
    ipad.bring_to_front()
    finger_hold(ipad, *middle(where(ipad, picture)), 60)
    ipad.click(f'{BAR} button:has-text("旋转")')
    mac.bring_to_front()
    mac.wait_for_selector(CROP, state="detached")
    for page in (mac, ipad):
        shows(page, picture, (BLUE, RED, YELLOW, GREEN))


# ---------------------------------------------------------------- iPad


def tablet(browser, server, at=(590, 330)):
    """iPad 上一块有一张图片的白板，图片没有选中。返回页面、编号、外框。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    drop(mac, encoded(quarters()), 600, 400)
    picture = placed(mac)
    wait_delivered(mac)
    ipad.wait_for_function("(id) => __t.strokeFields(id)", arg=picture)
    ipad.evaluate(
        """([id, x, y]) => {
          const { p } = __t.strokeFields(id);
          const [cx, cy] = __t.toBoard(590, 410);
          const [ax, ay] = __t.toBoard(x, y);
          __t.lookAt((p[0] + p[3]) / 2 + cx - ax, (p[1] + p[4]) / 2 + cy - ay);
        }""",
        [picture, *at],
    )
    ipad.bring_to_front()
    return ipad, picture, shows(ipad, picture)


def test_a_finger_turns_the_page_until_the_picture_is_picked(browser, server):
    """手指没选中图片时拖动是平移；点一下选中，再拖是挪图片；点别处取消选中。Pencil 照样在图上写字。"""
    ipad, picture, box = tablet(browser, server)
    cx, cy = middle(box)
    before = ipad.evaluate("() => __t.view()")
    finger_drag(ipad, (cx, cy), (cx + 60, cy + 50))
    ipad.wait_for_function("() => __t.viewStill()")
    now = ipad.evaluate("() => __t.view()")
    assert now[1] - before[1] > 30, "没有平移"
    fields = ipad.evaluate("(id) => __t.strokeFields(id).p", picture)

    cx, cy = middle(where(ipad, picture))
    finger_hold(ipad, cx, cy, 80)
    ipad.wait_for_selector(BAR, state="visible")
    assert ipad.locator(f"{BAR} button").all_inner_texts() == ["裁剪", "旋转", "删除", "更多"]
    finger_drag(ipad, (cx, cy), (cx - 90, cy - 40))
    assert ipad.evaluate("() => __t.view()") == now, "选中以后手指拖的是图片"
    moved = ipad.evaluate("(id) => __t.strokeFields(id).p", picture)
    assert moved[0] < fields[0] - 50

    # Pencil 在选中的图片上写字：图片不动，多了一笔
    box = where(ipad, picture)
    x, y = middle(box)
    pencil_stroke(ipad, [(x - 60 + i * 6, y + 20) for i in range(20)])
    wait_strokes(ipad, 2)
    assert ipad.evaluate("(id) => __t.strokeFields(id).p", picture) == moved
    assert black(*shot(ipad).getpixel((round(x), round(y + 20))))
    ipad.wait_for_selector(BAR, state="hidden")


def test_tapping_beside_the_picture_drops_the_selection(browser, server):
    ipad, picture, box = tablet(browser, server)
    finger_hold(ipad, *middle(box), 80)
    ipad.wait_for_selector(BAR, state="visible")
    frame, bar = ipad.locator(FRAME).bounding_box(), ipad.locator(BAR).bounding_box()
    assert abs(bar["y"] - (frame["y"] + frame["height"]) - 18) < 3, "操作条在图片下面"
    finger_hold(ipad, box[2] + 120, box[1] + 20, 80)
    ipad.wait_for_selector(BAR, state="hidden")


def test_the_bar_is_away_while_the_finger_drags(browser, server):
    ipad, _, box = tablet(browser, server)
    cx, cy = middle(box)
    finger_hold(ipad, cx, cy, 80)
    ipad.wait_for_selector(BAR, state="visible")
    seen = []
    touch_frames(
        ipad,
        [[(cx, cy)], [(cx + 20, cy + 10)], [(cx + 40, cy + 20)], [(cx + 60, cy + 30)]],
        gap_ms=60,
        on_start=lambda: ipad.evaluate(
            """(bar) => {
              window.__bar = [];
              const look = () => {
                window.__bar.push(document.querySelector(bar).offsetWidth > 0);
                if (window.__bar.length < 200) requestAnimationFrame(look);
              };
              look();
            }""",
            BAR,
        ),
    )
    ipad.wait_for_selector(BAR, state="visible")
    seen = ipad.evaluate("() => window.__bar")
    assert False in seen, "拖着的时候操作条还在"


def test_two_fingers_still_zoom_over_a_picked_picture(browser, server):
    """选中图片以后两指在它上面捏合：缩放白板，图片在板上的位置和大小不变。"""
    ipad, picture, box = tablet(browser, server)
    cx, cy = middle(box)
    finger_hold(ipad, cx, cy, 80)
    ipad.wait_for_selector(BAR, state="visible")
    fields = ipad.evaluate("(id) => __t.strokeFields(id).p", picture)
    zoom = ipad.evaluate("() => __t.scale()")
    touch_frames(ipad, [[(cx - 40 - i * 8, cy), (cx + 40 + i * 8, cy)] for i in range(10)])
    ipad.wait_for_function("(z) => __t.scale() > z * 1.3", arg=zoom)
    assert ipad.evaluate("(id) => __t.strokeFields(id).p", picture) == fields


def test_cropping_with_fingers(browser, server):
    """iPad：操作条里的裁剪；拖边、完成。再点一下选中的图片也是裁剪，取消不留痕迹。"""
    ipad, picture, box = tablet(browser, server)
    x0, y0, x1, y1 = box
    cx, cy = middle(box)
    finger_hold(ipad, cx, cy, 80)
    ipad.tap(f'{BAR} button:has-text("裁剪")')
    ipad.wait_for_selector(CROP, state="attached")
    assert ipad.locator(f"{BAR} button").all_inner_texts() == ["取消", "完成"]
    finger_drag(ipad, (x1, cy), (x0 + 180, cy))
    ipad.tap(f'{BAR} button:has-text("完成")')
    ipad.wait_for_selector(CROP, state="detached")
    left, _, right, _ = shows(ipad, picture, (RED, RED, BLUE, BLUE))
    assert abs(right - (x0 + 180)) < 2 and abs(left - x0) < 2
    # 快速点两下
    ipad.touchscreen.tap(x0 + 90, cy)
    ipad.touchscreen.tap(x0 + 90, cy)
    ipad.wait_for_selector(CROP, state="attached")
    finger_drag(ipad, (x0 + 90, y0), (x0 + 90, y0 + 60))
    ipad.tap(f'{BAR} button:has-text("取消")')
    ipad.wait_for_selector(CROP, state="detached")
    wait_box(ipad, picture, (left, y0, right, y1), 2)


def test_more_on_the_ipad_bar(browser, server):
    """更多里的剪切、拷贝、复制；长按页面粘贴，贴在按的地方。"""
    ipad, picture, box = tablet(browser, server)
    finger_hold(ipad, *middle(box), 80)
    ipad.tap(f'{BAR} button:has-text("更多")')
    assert ipad.locator(LABEL).all_inner_texts() == ["剪切", "拷贝", "复制"]
    ipad.tap(ITEM.format("剪切"))
    wait_strokes(ipad, 0)
    finger_hold(ipad, 420, 300, 900)
    ipad.wait_for_selector(MENU)
    assert ipad.locator(LABEL).all_inner_texts()[:2] == ["粘贴", "插入图片…"]
    ipad.tap(ITEM.format("粘贴"))
    wait_strokes(ipad, 1)
    assert same(middle(shows(ipad, placed(ipad))), (420, 300), 3)
    ipad.wait_for_selector(BAR, state="visible")


def test_inserting_a_picture_from_the_ipad_menu(browser, server, tmp_path):
    """长按页面 → 插入图片…：放在按的地方，选中；同一个文件再选一次又放一张。"""
    file = tmp_path / "照片.png"
    file.write_bytes(encoded(quarters(200, 100)))
    ipad = open_touch(browser, server.port, picker=True)
    for n in range(2):
        finger_hold(ipad, 400 + 300 * n, 250, 900)
        with ipad.expect_file_chooser() as chooser:
            ipad.tap(ITEM.format("插入图片…"))
        assert chooser.value.is_multiple()
        chooser.value.set_files(str(file))
        assert same(middle(shows(ipad, placed(ipad, n))), (400 + 300 * n, 250), 3)
        ipad.wait_for_selector(BAR, state="visible")


@real_clipboard
def test_pasting_a_copied_picture_on_the_ipad(browser, server):
    """在别的应用里拷的图片：长按页面，粘贴。剪贴板里没有图片时说一声。"""
    ipad = open_touch(browser, server.port, picker=True)
    copy_outside(ipad, encoded(quarters(200, 100)))
    finger_hold(ipad, 420, 300, 900)
    ipad.tap(ITEM.format("粘贴"))
    assert same(middle(shows(ipad, placed(ipad))), (420, 300), 3)
    ipad.evaluate("() => navigator.clipboard.writeText('字')")
    finger_hold(ipad, 800, 500, 900)
    ipad.tap(ITEM.format("粘贴"))
    ipad.wait_for_selector(NOTICE.format("剪贴板里没有图片"))


def test_when_the_clipboard_cannot_be_read(browser, server, tmp_path):
    """系统不让读剪贴板：说明用插入图片，插入图片照样能用。"""
    ipad = open_touch(browser, server.port, picker=True)
    ipad.evaluate(
        """() => {
          document.execCommand = () => false;
          Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
        }"""
    )
    finger_hold(ipad, 420, 300, 900)
    ipad.tap(ITEM.format("粘贴"))
    ipad.wait_for_selector(NOTICE.format("无法读取剪贴板"))
    file = tmp_path / "照片.png"
    file.write_bytes(encoded(quarters(200, 100)))
    finger_hold(ipad, 420, 300, 900)
    with ipad.expect_file_chooser() as chooser:
        ipad.tap(ITEM.format("插入图片…"))
    chooser.value.set_files(str(file))
    shows(ipad, placed(ipad))


def test_circling_only_a_picture_picks_it(browser, server):
    """iPad 的套索只圈到一张图片：和手指点它一样，有裁剪、旋转。"""
    ipad, picture, (x0, y0, x1, y1) = tablet(browser, server)
    ipad.click(LASSO_PK)
    loop = [(x0 - 20, y0 - 20), (x1 + 20, y0 - 20), (x1 + 20, y1 + 20), (x0 - 20, y1 + 20), (x0 - 20, y0 - 20)]
    path = []
    for (ax, ay), (bx, by) in zip(loop, loop[1:]):
        path += [(ax + (bx - ax) * i / 10, ay + (by - ay) * i / 10) for i in range(10)]
    pencil_stroke(ipad, [*path, loop[-1]])
    ipad.wait_for_selector(BAR, state="visible")
    assert "裁剪" in ipad.locator(BAR).inner_text()
    # 拿着套索时 Pencil 也能挪它
    cx, cy = middle((x0, y0, x1, y1))
    pencil_stroke(ipad, [(cx + i * 6, cy) for i in range(11)])
    assert where(ipad, picture)[0] - x0 > 40


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_a_small_picture_has_only_corners(browser, server, dark):
    """小于 60 点只有四个角；中间按得住、拖得动。"""
    mac = open_mac(browser, server.port)
    if dark:
        mac.emulate_media(color_scheme="dark")
    picture, box = picked(mac, encoded(quarters(50, 50)))
    assert mac.locator(DOTS).count() == 4 and mac.locator(SIDES).count() == 0
    cx, cy = middle(box)
    mouse_path(mac, [(cx, cy), (cx + 60, cy + 60), (cx + 100, cy + 80)])
    assert same(where(mac, picture), (box[0] + 100, box[1] + 80, box[2] + 100, box[3] + 80))


def test_the_library_still_makes_boards_from_pictures(browser, server):
    mac = open_mac(browser, server.port)
    before = mac.evaluate("() => __t.board().id")
    open_gallery(mac)
    drop(mac, encoded(quarters()), 600, 400)
    wait_doc(mac, before)
    assert mac.evaluate("() => __t.pictures().length") == 0
