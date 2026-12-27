"""浏览器用例共用的东西：起服务端、开页面、在页面上书写，以及几组常用操作。

fixture 在 conftest.py 里；这里只放普通函数和常量，用例直接 import。
页面里用的小工具在 probe.js（``window.__t``），由 :func:`prepare` 注入。
"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
from pathlib import Path

from whiteboard.config import Config
from whiteboard.runner import ServerThread

from e2e import own_library

IPAD_UA = (
    "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
# 别的触摸设备（安卓平板）：书写、手势和 iPad 一样，工具栏是普通那条
TABLET_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel Tablet) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# iPadOS 的 Safari 默认报桌面版 UA，只能靠有没有触摸点认出来
DESKTOP_SAFARI_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)

# 用哪个浏览器内核跑，默认 Chromium。CI 另外用 WebKit（iPad 上的 Safari 就是它）
# 跑一组冒烟用例：WB_BROWSER=webkit。
ENGINE = os.environ.get("WB_BROWSER", "chromium")
# 光标到一行的开头、末尾：macOS 的浏览器里 Home、End 不动光标
LINE_START, LINE_END = ("Meta+ArrowLeft", "Meta+ArrowRight") if sys.platform == "darwin" else ("Home", "End")

PROBE = (Path(__file__).with_name("probe.js")).read_text("utf-8")
ROOT = Path(__file__).resolve().parents[2]

# 没经过 prepare() 的页面（自己开的 context、tools/pan_bench.py）在这里补上 probe.js
ONLINE = f"() => {{ if (!window.__t) {{\n{PROBE}\n}} return __t.online(); }}"

# 关掉的菜单、面板、白板库会先淡出一小会儿再从页面上拿掉（motion.js 的 leave()），
# 那段时间里它还在、带着 .leaving。找「开着的那一个」用这几个选择器。
MENU = ".menu-layer:not(.leaving) .menu"
LIBRARY = ".gallery.library:not(.leaving)"


def gone(page, selector, timeout=3000):
    """等 selector 从页面上消失：关掉的东西要淡出完才真的没了。"""
    page.wait_for_function("(s) => !document.querySelector(s)", arg=selector, timeout=timeout)


def app_constant(path, name):
    """从应用源码里读一个数值常量（``const NAME = 120;`` 或 ``NAME: 120,``）。

    测试里非得按时间等的地方用它：等多久跟着应用里的取值走，改了常量不用再来改测试。
    """
    text = (ROOT / path).read_text("utf-8")
    match = re.search(rf"\b{name}\s*[:=]\s*(-?\d+(?:\.\d+)?)\b", text)
    if not match:
        raise LookupError(f"{path} 里找不到常量 {name}")
    value = match.group(1)
    return float(value) if "." in value else int(value)


# 笔具盘：松手前多少毫秒内的移动算进速度（pkpicker.js 的 TUNING）
VELOCITY_WINDOW_MS = app_constant("whiteboard/web/static/js/pkpicker.js", "VELOCITY_WINDOW_MS")
FLING_WINDOW = app_constant("packages/inksync/inksync/web/input-gesture.js", "FLING_WINDOW")


# ----------------------------------------------------------------- 环境


def chromium_path():
    """挑本机装着的最新那一版 Chromium。

    挑最新的是为了和 CI 对齐：CI 上没有 /opt/pw-browsers，走 Playwright 自带的
    那一版，而这里如果挑了台机器上碰巧留着的旧版本，本地全绿、CI 却红，
    而且看不出为什么。新版目录叫 chrome-linux64，旧版叫 chrome-linux，两种都认。
    """
    builds = []
    for pattern in ("chromium-*/chrome-linux/chrome", "chromium-*/chrome-linux64/chrome"):
        for candidate in Path("/opt/pw-browsers").glob(pattern):
            match = re.search(r"chromium-(\d+)", str(candidate))
            builds.append((int(match.group(1)) if match else 0, str(candidate)))
    if not builds:
        return None
    return max(builds)[1]


def free_port():
    """让系统给一个空闲端口。以前按当前毫秒数取 8000～9999，两次运行挨得近就会撞。"""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def make_config(tmp_path, port=None):
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / "data"
    config.port = port or free_port()
    return config


def start_server(tmp_path, port=None, prepare=None):
    """在后台线程里起一个白板服务端。``prepare(config)`` 在启动之前调用，用来摆好数据。

    调用方负责 ``stop()``；一般用 conftest 里的 ``server`` / ``make_server``。
    """
    config = make_config(tmp_path, port)
    if os.environ.get("WB_E2E_OWN"):
        own_library.install()
    if prepare is not None:
        prepare(config)
    thread = ServerThread(config, advertise=False)
    thread.start()
    return thread


# ----------------------------------------------------------------- 页面


def prepare(page):
    """给页面装上 probe.js（``window.__t``），之后每次加载都在。"""
    page.add_init_script(PROBE)
    return page


def wait_online(page, timeout=None):
    if timeout is None:
        page.wait_for_function(ONLINE)
    else:
        page.wait_for_function(ONLINE, timeout=timeout)


def triple_tap_status(page):
    """像人连点三下那样，快速点三下连接按钮（打开 / 关掉诊断面板）。

    每两下之间要在 ui.js 的 TRIPLE_TAP_MS 以内：直接按坐标点，不走 click 每次的可点性检查。
    """
    box = page.locator("#status").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    for _ in range(3):
        page.mouse.click(x, y)


def page_now(page):
    """页面自己的时钟（performance.now()），应用里的计时窗口都按它算。"""
    return page.evaluate("() => performance.now()")


def wait_page_ms(page, ms, since=None):
    """按页面自己的时钟，等到从 ``since``（默认是现在）起过了 ``ms`` 毫秒。

    只给确实要量时间的地方用：应用里按 performance.now() 计时的窗口（外壳断流、
    松手前停住）。和页面用同一个时钟比，不用再加余量去猜。
    """
    if since is None:
        since = page_now(page)
    page.wait_for_function("([since, ms]) => performance.now() - since > ms", arg=[since, ms])


def poll_page(page, check, arg=None, timeout=5000, interval=50):
    """在页面里反复调用异步的 ``check(arg)``，直到它返回真值，返回那个值；超时返回 None。

    ``wait_for_function`` 不等 Promise（异步函数返回的 Promise 本身就算真值），
    读剪贴板、IndexedDB 这类只有异步接口的条件用这个。
    """
    return page.evaluate(
        "async ([arg, timeout, interval]) => {"
        f" const check = {check};"
        " const end = performance.now() + timeout;"
        " for (;;) {"
        "   const value = await check(arg);"
        "   if (value) return value;"
        "   if (performance.now() > end) return null;"
        "   await new Promise((done) => setTimeout(done, interval));"
        " } }",
        [arg, timeout, interval],
    )


def wait_seq(page, other):
    """等 ``page`` 收齐 ``other`` 已经确认过的全部操作（两边的 lastSeq 对齐）。

    要比较两台设备上的内容时先等这个：对端的广播和发送端的回执不保证谁先到。
    """
    seq = other.evaluate("() => __t.received()")
    page.wait_for_function("(seq) => __t.received() >= seq", arg=seq)


def go_offline(page):
    """断网。``set_offline`` 不会马上切断已经连上的 WebSocket，之后写的还送得出去，所以要另外关掉它，
    再等页面自己认出来断了。"""
    page.context.set_offline(True)
    page.evaluate("() => __t.loseConnection()")
    page.wait_for_function("() => __t.offline()")


def go_online(page, timeout=15_000):
    """恢复网络，等连上（重试的间隔最长 3 秒）。"""
    page.context.set_offline(False)
    page.wait_for_function("() => __t.joined()", timeout=timeout)


def wait_delivered(page, timeout=15_000):
    """写的都送到了：每一步都收到了回执，待发队列空了。要测「回执都到了之后才断线」也先等这个。"""
    page.wait_for_function("() => __t.joined() && __t.allSent()", timeout=timeout)


def reload(page):
    page.reload()
    wait_online(page)


def new_page(browser, *, viewport=(1180, 820), user_agent=None, touch=False):
    options = {"viewport": {"width": viewport[0], "height": viewport[1]}, "has_touch": touch}
    if user_agent:
        options["user_agent"] = user_agent
    return prepare(browser.new_context(**options).new_page())


def open_mac(browser, port):
    """Mac 上的窗口。"""
    page = new_page(browser, viewport=(1200, 800))
    page.goto(f"http://127.0.0.1:{port}/?role=mac")
    wait_online(page)
    return page


def open_touch(browser, port, picker=False):
    """一台触摸设备。笔具盘只有 iPad 上有：``picker=True`` 时是 iPad（工具栏是笔具盘），
    默认是一台安卓平板——书写和手势照 iPad 那一套，工具栏是普通那条。"""
    page = new_page(browser, user_agent=IPAD_UA if picker else TABLET_UA, touch=True)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    return page


def open_pages(browser, port, picker=False):
    """开两个页面：Mac 窗口和一台触摸设备（见 :func:`open_touch`），两边都连上之后返回。

    只用得到其中一边的用例直接用 :func:`open_mac` / :func:`open_touch`，省一个页面。
    """
    return open_mac(browser, port), open_touch(browser, port, picker)


# ----------------------------------------------------------------- 书写


# 在页面里合成指针事件，可以指定 pointerType，用来验证 Pencil 相关行为。
# isPrimary 和浏览器一样：同一种指针里，落下时屏幕上没有别的那一根才是主指针（第二根手指不是）。
# 输入层靠它认出新的一次触摸（见 input.js 的 dropStaleTouches），全标成 true 会把第一根手指当成幽灵。
FIRE = """
([type, x, y, pointerType, pointerId, pressure]) => {
  const stage = document.getElementById('stage');
  const down = window.__fireDown || (window.__fireDown = {});
  const kind = down[pointerType] || (down[pointerType] = { ids: new Set(), primary: null });
  if (type === 'pointerdown') {
    if (!kind.ids.size) kind.primary = pointerId;
    kind.ids.add(pointerId);
  }
  stage.dispatchEvent(new PointerEvent(type, {
    clientX: x, clientY: y, pointerType, pointerId, pressure,
    buttons: type === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true,
    isPrimary: kind.primary === pointerId,
  }));
  if (type === 'pointerup' || type === 'pointercancel') kind.ids.delete(pointerId);
}
"""


def fire(page, kind, x, y, pointer_type="pen", pointer_id=1, pressure=0.6):
    """派发一个指针事件。kind 是 down / move / up / cancel。"""
    page.evaluate(FIRE, [f"pointer{kind}", x, y, pointer_type, pointer_id, pressure])


def draw(page, points, pointer_type="pen", pointer_id=1, pressure=0.6):
    fire(page, "down", *points[0], pointer_type, pointer_id, pressure)
    for x, y in points[1:]:
        fire(page, "move", x, y, pointer_type, pointer_id, pressure)
    fire(page, "up", *points[-1], pointer_type, pointer_id, 0)


def stroke_count(page):
    return page.evaluate("() => __t.strokeCount()")


def wait_strokes(page, count, timeout=4000):
    page.wait_for_function(f"() => __t.strokeCount() === {count}", timeout=timeout)


def view(page):
    """视口的平移量 [x, y]。"""
    return page.evaluate("() => __t.view()")


def screen_of_first_stroke(page):
    """第一条笔画起点在屏幕上的位置。"""
    return page.evaluate("() => __t.strokeStart()")


def pick_pixel_eraser(page):
    """经工具栏切到像素橡皮。"""
    page.click('button[aria-label="橡皮擦"]')
    if page.locator("#props").count():
        # Mac：选着橡皮时左边的属性面板里就是擦法
        page.click("#props .seg button:nth-child(2)")
    else:
        page.click('button[title="颜色与粗细"]')
        page.click(".popover .seg button:nth-child(2)")
        page.keyboard.press("Escape")
    assert page.evaluate("() => __t.eraserMode()") == "pixel"


def mask_chains(op):
    """``wait_for_function`` 用：某条笔画的遮罩链数满足 op（如 ``"> 0"``）。参数是 ``[id]``。"""
    return f"([id]) => {{ const chains = __t.maskChains(id); return chains !== null && chains {op}; }}"


# ----------------------------------------------------------------- 白板选择界面


def finger_tap(page, selector, hold_ms=300):
    """像手指那样点一下：按下、停 ``hold_ms`` 再抬起（走 CDP 的真触摸事件）。

    Playwright 的 ``tap()`` 按下和抬起之间没有间隔，真手指点一下在玻璃上要停一两百毫秒，
    慢一点的会到 300ms：按住多久算长按，要用这个测。
    """
    box = page.locator(selector).bounding_box()
    finger_hold(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, hold_ms)


# WebKit 没有 CDP，造不出真的触摸：按下时落在屏幕上那一点的元素上，之后都归它（和手指一样），浏览器自己的
# 手势和补的 click 没有
TOUCH = """([type, x, y, pointerType, pointerId]) => {
  const held = window.__touched || (window.__touched = {});
  if (type === 'pointerdown') held[pointerId] = document.elementFromPoint(x, y) || document.body;
  held[pointerId].dispatchEvent(new PointerEvent(type, {
    clientX: x, clientY: y, pointerType, pointerId, pressure: type === 'pointerup' ? 0 : 0.5,
    buttons: type === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true, isPrimary: pointerId % 10 === 1,
  }));
}"""


class Touches:
    """一只手：``send(frame)`` 告诉浏览器现在每根手指在哪，空的一帧是全部抬起。Chromium 上是 CDP 的真触摸事件。"""

    def __init__(self, page):
        self.page, self.now = page, []
        self.cdp = page.context.new_cdp_session(page) if ENGINE == "chromium" else None

    def send(self, frame):
        last, self.now = self.now, list(frame)
        if self.cdp is not None:
            kind = "touchEnd" if not frame else "touchMove" if last else "touchStart"
            points = [{"x": x, "y": y, "id": i + 1, "radiusX": 8, "radiusY": 8} for i, (x, y) in enumerate(frame)]
            self.cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})
            return
        # 一帧里手指可以变多变少：多出来的是刚按下，没了的在原处抬起
        for i, (x, y) in enumerate(frame):
            self.page.evaluate(TOUCH, ["pointermove" if i < len(last) else "pointerdown", x, y, "touch", 101 + i])
        for i, (x, y) in list(enumerate(last))[len(frame) :]:
            self.page.evaluate(TOUCH, ["pointerup", x, y, "touch", 101 + i])

    def __enter__(self):
        return self

    def __exit__(self, *_failed):
        if self.cdp is not None:
            self.cdp.detach()


def finger_hold(page, x, y, hold_ms, during=None):
    """手指在窗口坐标 (x, y) 按下、停 ``hold_ms`` 再抬起（CDP 的真触摸事件，落在那里真正的元素上）。
    ``during`` 给了的话，抬起之前调一下它（看按住时屏幕上是什么样）。"""
    with Touches(page) as hand:
        hand.send([(x, y)])
        page.wait_for_timeout(hold_ms)  # 手指停在玻璃上的时间本身就是被测的条件
        if during is not None:
            during()
        hand.send([])


def finger_drag(page, start, end, steps=12, hold_ms=0):
    """一根手指从 ``start`` 按下（先停 ``hold_ms``），分 ``steps`` 步移到 ``end`` 再抬起（CDP 真触摸事件）。"""
    with Touches(page) as hand:
        hand.send([start])
        if hold_ms:
            page.wait_for_timeout(hold_ms)  # 按住的时间本身就是被测的条件
        for step in range(1, steps + 1):
            hand.send([tuple(a + (b - a) * step / steps for a, b in zip(start, end))])
        hand.send([])


def touch_frames(page, frames, gap_ms=16, on_start=None):
    """真触摸事件：``frames`` 是一串「这一刻每根手指在哪」（第一帧按下，其余是移动），最后全部抬起。
    ``on_start`` 给了的话，在按下之后、移动之前调用。"""
    with Touches(page) as hand:
        hand.send(frames[0])
        if on_start is not None:
            on_start()
        for frame in frames[1:]:
            page.wait_for_timeout(gap_ms)  # 手指每一帧之间的间隔，和真机的触摸节奏一样
            hand.send(frame)
        hand.send([])


def pencil_stroke(page, points):
    """真的「笔」指针（CDP 的 pointerType pen）：按点上的元素命中，和 Pencil 落在屏幕上一样。
    ``draw`` 直接往 #stage 上发事件，测不出盖在 #stage 上面的界面会不会截走 Pencil。"""
    if ENGINE != "chromium":
        for i, (x, y) in enumerate(points):
            page.evaluate(TOUCH, ["pointermove" if i else "pointerdown", x, y, "pen", 1])
        page.evaluate(TOUCH, ["pointerup", *points[-1], "pen", 1])
        return
    cdp = page.context.new_cdp_session(page)
    try:
        for i, (x, y) in enumerate(points):
            kind = "mousePressed" if i == 0 else "mouseMoved"
            cdp.send(
                "Input.dispatchMouseEvent",
                {
                    "type": kind,
                    "x": x,
                    "y": y,
                    "button": "left",
                    "buttons": 1,
                    "clickCount": 1,
                    "pointerType": "pen",
                    "force": 0.5,
                },
            )
        x, y = points[-1]
        cdp.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1, "pointerType": "pen"},
        )
    finally:
        cdp.detach()


def open_gallery(page):
    """点「白板库」，等白板库画出来。"""
    page.click('button[aria-label="白板库"]')
    page.wait_for_selector(LIBRARY)
    # 刚关掉的那个白板库还在淡出的话，等它走完：两个白板库同时在，找东西会找到两份
    gone(page, ".gallery.leaving")


KIND_LABELS = {"笔记": "向下延伸", "大白板": "四向延伸"}


def new_board(page, kind="笔记"):
    """白板库 → 新建白板 → 选一种（「笔记」即向下延伸，「大白板」即四向延伸），等切过去
    之后返回新白板的 id。"""
    before = page.evaluate("() => __t.board().id")
    if not page.query_selector(LIBRARY):
        open_gallery(page)
    page.click(".lib-new")
    page.click(f'.kind-tile:has-text("{KIND_LABELS[kind]}")')
    page.wait_for_function("(was) => __t.board().id !== was", arg=before)
    if kind == "笔记":
        page.wait_for_function("() => __t.board().kind === 'note'")
    gone(page, ".gallery")
    return page.evaluate("() => __t.board().id")


def new_folder(page, name=None):
    """点边栏的「新建文件夹」：最后多一行，名字框直接进入编辑、默认名全选；输入名字
    （或保留默认名）后回车。要已经在白板库里。"""
    page.click('.lib-side button[aria-label="新建文件夹"]')
    field = page.wait_for_selector('.lib-nav-edit[data-focus-key="folder-edit"]')
    page.wait_for_function("() => document.activeElement && document.activeElement.dataset.focusKey === 'folder-edit'")
    if name is not None:
        page.keyboard.type(name)
    page.keyboard.press("Enter")
    target = name if name is not None else field.get_attribute("value")
    page.wait_for_selector(folder_row(target))  # 服务端建好、名单传回来才有这一行
    return target


def folder_row(name):
    """边栏里这个文件夹那一行。"""
    return f'.lib-side .lib-nav[data-folder="{name}"]'


def gallery_with_folder(page, name=None):
    """打开白板库、新建一个文件夹，返回文件夹的名字。"""
    open_gallery(page)
    name = new_folder(page, name)
    page.wait_for_selector(folder_row(name))
    return name


def board_menu(page, board_id=None):
    """在白板卡片上右键（不给 id 就是第一块），等菜单出来。"""
    card = f'.board-item[data-board="{board_id}"]' if board_id else ".board-item[data-board]"
    page.click(card, button="right")
    page.wait_for_selector(MENU)


def menu_pick(page, *labels):
    """在打开的菜单里一层层点下去，例如 ``menu_pick(page, "移到文件夹", "fs")``。
    Mac 上文件夹不多时直接列在菜单里，「移到文件夹」只是它们上面的小标题，不用点。"""
    for label in labels:
        if page.locator(f'{MENU} .menu-cap:text-is("{label}")').count():
            continue
        page.click(f'{MENU} .menu-item:has(.menu-label:text-is("{label}"))')


# Mac 顶栏没有「更多」：开关在白板设置的「这台 Mac」那一节，回到内容在缩放菜单里，清空在白板设置最下面
MAC_SWITCHES = ("文字工具", "页码滑条")


def _desk(page):
    return page.locator('#toolbar button[aria-label="更多"]').count() == 0


def more_pick(page, label):
    """「更多」里的一项（手指书写、形状识别、清空白板…）。Mac 上同样的东西挪到了白板设置和缩放菜单。"""
    if not _desk(page):
        page.click('#toolbar button[aria-label="更多"]')
        menu_pick(page, label)
    elif label in MAC_SWITCHES:
        page.click('#topbar button[aria-label="白板设置"]')
        page.click(f'.panel-settings [role="switch"][aria-label="{label}"]')
        page.keyboard.press("Escape")
        gone(page, ".panel-settings")
    elif label == "回到内容":
        page.click("#zoombar .zoom-val")
        menu_pick(page, label)
    else:
        page.click('#topbar button[aria-label="白板设置"]')
        page.click(f'.panel-settings button:has-text("{label}")')


def more_checked(page, label):
    """「更多」里某个开关是不是开着（看完关上）。Mac 上看白板设置里的开关。"""
    if _desk(page):
        page.click('#topbar button[aria-label="白板设置"]')
        checked = page.locator(f'.panel-settings [role="switch"][aria-label="{label}"]').is_checked()
        page.keyboard.press("Escape")
        gone(page, ".panel-settings")
        return checked
    page.click('#toolbar button[aria-label="更多"]')
    item = page.wait_for_selector(f'{MENU} .menu-item:has(.menu-label:text-is("{label}"))')
    checked = item.get_attribute("aria-checked") == "true"
    page.keyboard.press("Escape")
    gone(page, ".menu")
    return checked


def file_into(page, folder):
    """用右键菜单把（唯一那块）白板移到 folder。"""
    board_menu(page)
    menu_pick(page, "移到文件夹", folder)
    page.wait_for_function("(f) => __t.boards().every(b => b.folder === f)", arg=folder)


def all_in_folder(folder):
    """``wait_for_function`` 用：所有白板都在 folder 里。"""
    return f"() => __t.boards().every(b => b.folder === {folder!r})"


# mouse_drag 的 ready：指着的文件夹（或「移出」按钮）亮起来了
DROP_TARGET_LIT = "() => !!document.querySelector('.drop-target')"
# mouse_drag 的 ready：空位让到了白板卡片的最后（别的卡片已经让开；「新建」不算）
SLOT_IS_LAST = (
    "() => { const items = document.querySelectorAll("
    "'.gallery-grid .board-item[data-board], .gallery-grid .board-item.slot');"
    " return items.length > 0 && items[items.length - 1].classList.contains('slot'); }"
)


def mouse_drag(page, from_sel, to_sel, ready, steps=12, at=(0.5, 0.5)):
    """鼠标拖一张卡片，停在落点上等 ``ready`` 成立再松手。

    ``ready`` 是页面上看得见的结果，比如 :data:`DROP_TARGET_LIT`、:data:`SLOT_IS_LAST`：
    让位要在同一个插入位置停够 REORDER_DELAY（见 dragsort.js），等的是它真的让开了。
    ``at`` 是落点在目标元素上的相对位置。
    """
    a = page.locator(from_sel).bounding_box()
    b = page.locator(to_sel).bounding_box()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(a["x"] + a["width"] / 2 + 12, a["y"] + a["height"] / 2, steps=3)
    page.mouse.move(b["x"] + b["width"] * at[0], b["y"] + b["height"] * at[1], steps=steps)
    page.wait_for_function(ready)
    page.mouse.up()


# ----------------------------------------------------------------- 笔具盘


PICKER = "#pk-host .pk-picker"
GRIP = "#pk-host .pk-grip"


def enable_pk_picker(page):
    """等 iPad 上的笔具盘装好（页面要用 ``picker=True`` 打开）。"""
    page.wait_for_selector(PICKER, timeout=20000)
    page.wait_for_selector('#pk-host [data-tool="pen"]')


def center(page, selector):
    return page.evaluate("(sel) => __t.center(sel)", selector)


# 这个元素和它里面的元素上没有正在走的动画（CSS 过渡也算）
STILL = (
    "(sel) => { const el = document.querySelector(sel);"
    " return !!el && el.getAnimations({ subtree: true }).length === 0; }"
)


def wait_still(page, selector=PICKER, timeout=None):
    """等动画走完：贴边、收起、展开、面板淡出都是 CSS 过渡。"""
    if timeout is None:
        page.wait_for_function(STILL, arg=selector)
    else:
        page.wait_for_function(STILL, arg=selector, timeout=timeout)


def settled_center(page, selector=GRIP):
    """贴边、收起都带动画：等工具盘的动画都走完再量，否则抓到的是半路上的坐标。"""
    wait_still(page)
    return center(page, selector)


def picker_top(page):
    return page.evaluate(f"() => document.querySelector('{PICKER}').getBoundingClientRect().top")


def pk_form(page):
    return page.evaluate("() => { const { state, dock } = __t.picker(); return [state, dock]; }")


def minimize_picker(page, corner="br"):
    page.evaluate("(c) => __t.minimizePicker(c)", corner)
    page.wait_for_function("() => __t.picker().state === 'minimized'")


def drag(page, x0, y0, x1, y1, steps=12):
    """慢放：终点停住一下再松手，速度归零，工具盘就以松手点为停点。"""
    page.mouse.move(x0, y0)
    page.mouse.down()
    for i in range(1, steps + 1):
        page.mouse.move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
    hold_still(page)
    page.mouse.move(x1, y1)
    page.mouse.up()


def hold_still(page):
    """拖着不动，停过算速度的那段时间（工具盘的和白板的，取长的）：松手时速度归零，算慢放。

    「手停住了」本身就是一段时间，只能按时间等（按页面的时钟，见 :func:`wait_page_ms`）。
    """
    wait_page_ms(page, max(VELOCITY_WINDOW_MS, FLING_WINDOW))


def fling(page, x0, y0, x1, y1, steps=5):
    """甩：一路不停直接松手，工具盘按惯性推算停点。

    步数要少。每一次 mouse.move 都是一趟 CDP 往返、大约 17 ms，12 步就铺开到
    200 ms，而速度只取最后 VELOCITY_WINDOW_MS（100 ms）里的采样，算出来是
    「半程距离 ÷ 100 ms」，正好压在 FLING_SPEED 上：实测六次里两次落到 924 和
    1183，被当成慢放，这一条就成了三成概率失败的用例。步数减到 5，每一步跨的
    距离变成三倍，速度离阈值就有足够余量了。
    """
    page.mouse.move(x0, y0)
    page.mouse.down()
    for i in range(1, steps + 1):
        page.mouse.move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
    page.mouse.up()


def nudge(page, x, y, offsets, pause=0):
    """按下、沿 offsets 一点点挪、松手——「蹭一下」。``pause`` 是每挪一下之后停多久（毫秒）。"""
    page.mouse.move(x, y)
    page.mouse.down()
    for dx, dy in offsets:
        page.mouse.move(x + dx, y + dy)
        if pause:
            # 这是手移动的节奏，不是在等什么：慢慢蹭和一下划过去是两种手势
            page.wait_for_timeout(pause)
    page.mouse.up()


# ----------------------------------------------------------------- 权限和本地进程


def serve_with_perms(page, perms):
    """让这一页重新加载时，按一份改过的权限清单启动。

    服务端是按对端地址发权限的，测试里连不上非本机地址，只能在客户端这边改。

    别用 ``page.route`` 拦下首页再 ``fulfill`` 一份改过的 HTML：那样文档是
    Playwright 伪造的，不是从真实网络端点来的，新版 Chromium 因此不把它归到
    「本地地址空间」，页面再连 ``ws://127.0.0.1`` 就成了跨地址空间请求，被
    Local Network Access 检查拦掉（``ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS``），
    net.status 永远到不了 online。Chromium 1194 还放行，1243 开始拦。

    客户端只在启动时读一次 ``documentElement.dataset.perms``（见 app.js 的
    resolvePerms），而 type=module 的脚本在解析完才执行，所以在 document_start
    把这个属性改掉就够了，首页仍然是服务端原样发的。
    """
    page.add_init_script(
        """(() => {
          const perms = %r;
          const apply = () => {
            if (!document.documentElement) return false;
            document.documentElement.dataset.perms = perms;
            return true;
          };
          if (!apply()) {
            new MutationObserver((_, observer) => {
              if (apply()) observer.disconnect();
            }).observe(document, { childList: true });
          }
        })();"""
        % perms
    )
    reload(page)
    assert page.evaluate("() => document.documentElement.dataset.perms") == perms


def arriving_late(script):
    """``script`` 放好 ``window.pywebview``。真应用里 pywebview 给接口可能比界面建好还晚；
    测试里提前放好的话，页面只在启动时看一眼接口在不在也照样通过（1.3.3 的 Mac 窗口就这样少了半个设置页）。

    服务端也发地址和存储目录，真应用里两边一样；测试里给的是假的，所以等服务端的先到，免得被盖掉。"""
    return (
        "(() => { let ready = 0; const timer = setInterval(() => {"
        " const told = document.readyState === 'complete' && window.__t ? __t.toldByServer() : null;"
        " if (told === null) return;"
        " ready = ready || Date.now();"
        " if (!told && Date.now() - ready < 8000) return;"
        f" clearInterval(timer); {script}"
        " dispatchEvent(new CustomEvent('pywebviewready')); }, 5); })();"
    )


# 假的本地接口（真的是 whiteboard/app.py 的 NativeApi）。全部测试只用这一份，
# tests/test_native_stub.py 核对方法名、参数个数和 info() 报的每一项都和真的一样：真的改了，那里先红。
NATIVE_INFO = {
    "native": True,
    "version": "1.3.0",
    "packaged": True,
    "hostname": "MacBook.local",
    "port": 0,  # 0 和空的 urls 换成这一页自己的
    "urls": [],
    "data_dir": "/Users/me/Documents/白板",
    "remote_permissions": {"manage": True, "settings": False, "clear": False, "export": True},
    "apps": [],
    "ipad_home": "",
    "log": "/Users/me/Library/Logs/Whiteboard/whiteboard.log",
    "releases": "https://github.com/Maimai-l/white-board/releases",
    "updates": {
        "updater": "sparkle",
        "version": "1.3.0",
        "build": "20261201.000000",
        "channel": "stable",
        "feed": "",
        "framework": "",
        "public_key": True,
        "started": True,
        "error": None,
    },
}
# 用户还没给别的设备放开任何一项
NO_PERMISSIONS = dict.fromkeys(NATIVE_INFO["remote_permissions"], False)
# 每个方法在页面里怎么回。known 是 info() 报的那一份，改了的留着
NATIVE_METHODS = {
    "info": "() => structuredClone(known)",
    "copy_log": "() => true",
    "zoom_window": "() => true",
    "check_update_now": "() => ({ status: 'sparkle', version: known.version })",
    "set_remote_permission": "(name, on) => { known.remote_permissions[name] = !!on; return { ...known.remote_permissions }; }",
    "set_ipad_home": "(name) => (known.ipad_home = name)",
    "save_png": "(data, suggested) => `/Users/me/Downloads/${suggested}`",
    "save_profile": "() => '/Users/me/Downloads/whiteboard.mobileconfig'",
    "export_doc": "(board, options) => '/Users/me/Downloads/export.pdf'",
    "choose_data_dir": "() => null",
    "open_data_dir": "() => true",
    "open_external": "(url) => true",
}


def native_stub(**info):
    """Mac 窗口里的那份接口，给 ``add_init_script`` 用；``info`` 盖住 info() 报的那几项。

    页面叫过它什么记在 ``window.__asked``：方法名 → 每次的参数。
    """
    unknown = set(info) - set(NATIVE_INFO)
    assert not unknown, f"真的接口不报这几项：{unknown}"
    known = json.dumps({**NATIVE_INFO, **info}, ensure_ascii=False)
    methods = ", ".join(f"{name}: {body}" for name, body in NATIVE_METHODS.items())
    return arriving_late(f"""
  const known = {known};
  known.port = known.port || Number(location.port);
  if (!known.urls.length) known.urls = [location.origin + '/'];
  window.__asked = {{}};
  window.pywebview = {{ api: {{}} }};
  for (const [name, answer] of Object.entries({{ {methods} }})) {{
    window.pywebview.api[name] = async (...given) => {{
      (window.__asked[name] = window.__asked[name] || []).push(given);
      return answer(...given);
    }};
  }}
""")


def native_window(browser, port, size=(1200, 800), query="", **info):
    """Mac 应用的窗口，打开白板并拿到了本地接口。"""
    page = new_page(browser, viewport=size)
    page.add_init_script(native_stub(**info))
    page.goto(f"http://127.0.0.1:{port}/?role=mac{query}")
    wait_online(page)
    page.wait_for_function("() => __t.nativeReady()", timeout=15000)
    return page


def as_native(page, **info):
    """把这一页变成「本地进程里的那个窗口」，重新加载后生效。"""
    page.add_init_script(native_stub(**info))
    reload(page)
    page.wait_for_function("() => __t.nativeReady()", timeout=15000)
