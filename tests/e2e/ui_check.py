"""把界面的一个状态截图存档并检查（test_ui_states.py、test_ui_hard.py 用）。

``check(page, 名字)`` 看的都是页面上实际画出来的样子（规则在 ui_check.js），浅色和深色各查一遍：

1. 看得见的控件和弹出层都在窗口里，没有被窗口边裁掉；
2. 弹出层（菜单、面板、对话框）不盖住工具栏、顶栏、缩放这些常驻的条，常驻的条之间也不互相压；
3. 每个看得见的按钮正中那一点点下去，点到的就是它自己（没有被别的东西挡住）；
4. 字、图标和按钮没有被裁掉一截；滚动的地方都滚得到；按钮里的字不折行；有省略号的至少留下三个字宽；
5. 字不叠在别的字和图标上，按钮不叠在一起，都不伸出自己的按钮和自己那一块；
6. 字看得清：和底色的对比度至少 2:1；
7. 竖着滚的地方横向滚不动；
8. 滚动条浮在内容上面，右边让开 6 点；
9. 上下排着的同一类字、左右排着的按钮、上下两行最右边的按钮对得齐（差 1 到 4 点算没对齐，差得更多是有意缩进）；
10. 图标的大小写明了，不靠浏览器猜（旧的 iPadOS 猜得和新浏览器不一样）；
11. 图标里画着东西，不是一块空的；
12. 卡片里的字和图标离左右两边至少 6 点。

截图在 test-results/ui-states/，深色的名字后面加 -dark（CI 都存，本机只存有问题的，见 ``check``）。
合并前 tools/compare_screens.py 拿它们和上一版逐张比，所以同一份代码每次要画得一样：每次都不同的东西
（时间、端口、二维码、诊断条上的数字）截图时换成固定的，见 STEADY。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from e2e.support import arriving_late, new_page, wait_online

SHOTS = Path(__file__).resolve().parents[2] / "test-results" / "ui-states"
# 每个菜单、面板摆在哪个状态里（tools/ui_surfaces.py），那时屏幕上该看得见什么
SURFACES = json.loads(Path(__file__).with_name("ui_surfaces.json").read_text("utf-8"))
SCRIPT = Path(__file__).with_name("ui_check.js").read_text("utf-8")

# 常驻的条：弹出层不能压在它们上面，它们之间也不能互相压
# Mac 顶上一行是透明的拖动区域，看得见的是浮在上面的几块（左边白板名、正中工具、右边三个按钮）
BARS = [
    ".top-island",
    "#topbar #topright",
    "#toolbar",
    "#zoombar",
    "#historybar",
    "#props",
    "#topleft",
]
# 停在底下的笔具盘：弹出层也不能压住它（停在左边、上面时面板盖住它是有意的，036）。不进 BLOCKS：里面的笔
# 本来就只露出半截
PICKER_BAR = '#pk-host .pk-picker[data-dock="bottom"]:not([data-state="minimized"])'
# 弹出层
POPUPS = [
    ".menu",
    ".popover",
    ".panel",
    ".dialog",
    ".lib-new-panel",
    ".export-dialog",
    ".notice",
    ".toast",
    ".tipbox",
    ".export-bar",
    ".export-adjust-hint",
    "#pk-host .pk-pop[data-open]",
]
# 除了条和弹出层，还有哪些各自成一块、里面的东西要互相比的
BLOCKS = [
    *BARS,
    *POPUPS,
    ".text-format",
    ".text-format-menu",
    ".drop-zone-card",
    ".scrubber-bubble",
    ".lasso-menu",
    ".selection-bar",
    ".text-lock",
    "#rec",
    "#mac-lost",
    ".app-viewer-head",
    "#topbar",
    ".gallery",
]

MAC_SIZES = {"mac-min": (800, 560), "mac": (1440, 900)}
TOUCH_SIZES = {"ipad": (1180, 820), "ipad-portrait": (820, 1180), "ipad-half": (507, 820), "ipad-third": (320, 820)}

STOPPED = """() => !document.querySelector('.leaving, .lifted, .scrubber[data-state="scroll"]:not([hidden])')
  && document.getAnimations().every((a) => !(a instanceof CSSAnimation) || a.playState !== 'running')
  && !document.getAnimations().some((a) => a instanceof CSSTransition && a.playState === 'running'
    && !/color|opacity|shadow|fill|background/.test(a.transitionProperty))"""
FRAMES = "() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))"
# 换深浅色时颜色是渐变过去的：直接到头
RECOLOURED = "() => { for (const a of document.getAnimations()) if (a instanceof CSSTransition) a.finish(); }"
# 截图里每次都不同的东西换成固定的，返回后由 AS_IT_WAS 换回来。二维码涂黑，大小和位置还看得到
STEADY = r"""() => {
  const was = (window.__steady = []);
  // 诊断文字隔一会儿自己刷新，换了字也会被改回去：截图时放一个替身
  for (const perf of document.querySelectorAll('#perf')) {
    const twin = perf.cloneNode(false);
    twin.textContent = '诊断';
    perf.replaceWith(twin);
    was.push({ node: twin, back: () => twin.replaceWith(perf) });
  }
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const node = walk.currentNode, text = node.data;
    const steady = text
      .replace(/((?:\d{1,3}\.){3}\d{1,3}|\.local|localhost):\d{4,5}/g, '$1:8848')
      .replace(/(\d{4}年)?\d{1,2}月\d{1,2}日/g, '12月20日')
      .replace(/\b\d{1,2}:\d{2}\b/g, '12:34');
    if (steady !== text) { was.push({ node, back: () => { node.data = text; } }); node.data = steady; }
  }
  for (const code of document.querySelectorAll('img[src*="/api/qr"]')) {
    const filter = code.style.filter;
    was.push({ node: code, back: () => { code.style.filter = filter; } });
    code.style.filter = 'brightness(0)';
  }
}"""
# 返回换上去的是不是都还在：列表取到新数据会重画，刚换好的又变回真的
AS_IT_WAS = """() => {
  const held = window.__steady.every(({ node }) => node.isConnected);
  for (const { back } of window.__steady.splice(0)) back();
  return held;
}"""


# 悬停提示要停 0.6 秒才出来，鼠标正好停在按钮上的截图里时有时无：只在专门看它的几张（tip-first、tip-last）里留着
NO_TIPS = ".tipbox { visibility: hidden !important; }"


# 页面图最多等这么久（毫秒）。有的状态就是图一直不来，不能当成失败
PAGES_WAIT = 3000


def picture(page, shot):
    style = "" if "-tip-" in shot.name else NO_TIPS
    page.evaluate(
        """async (most) => {
          const until = performance.now() + most;
          while (window.__t && !__t.pagesDrawn() && performance.now() < until)
            await new Promise((done) => setTimeout(done, 50));
          await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
        }""",
        PAGES_WAIT,
    )
    for _ in range(5):
        page.evaluate(STEADY)
        try:
            # 还在走的过渡直接到头：按钮的底色、阴影停在半路上，每次深浅不同
            page.screenshot(path=str(shot), animations="disabled", style=style)
        finally:
            held = page.evaluate(AS_IT_WAS)
        if held:
            return


def look(page, label, shoot=True):
    SHOTS.mkdir(parents=True, exist_ok=True)
    shot = SHOTS / f"{label}.png"
    if shoot:
        picture(page, shot)
    problems = page.evaluate(SCRIPT, {"bars": [*BARS, PICKER_BAR], "popups": POPUPS, "blocks": ",".join(BLOCKS)})
    if problems and not shoot:
        picture(page, shot)
    return [f"{label}：{p}" for p in problems]


def still(page):
    """等画面停下来。打开菜单之前也用：旁边的条还在展开时，菜单的位置差半个到一个点。

    先过两帧再看：刚做的事要到下一帧才动起来（滚动时的滑条、卡片挪位置），马上看会以为已经停了。
    """
    page.evaluate(FRAMES)
    page.wait_for_function(STOPPED, timeout=5000)
    page.evaluate(FRAMES)


def check(page, label, dark=None):
    """截图存档，然后检查。返回问题清单（空就是没问题）。

    ``dark``：深色也查一遍。深浅色只换颜色、不换布局，所以默认每种外框只在一个尺寸上查；深色的截图
    有问题时才存，环境变量 WB_DARK_SHOTS=1 时都存（挨个看样子时用）。
    """
    # 等刚关掉的东西淡出完、刚打开的东西进场完：截图和检查看的是停下来之后的样子。
    # 挪位置、变大小的过渡也等：笔具盘里的颜色从工具那边滑过来、边栏展开，机器快时会在半路上检查
    still(page)
    problems = look(page, label)
    for name, where in SURFACES.items():
        if where.get("look") == label and not page.locator(where["shows"]).first.is_visible():
            problems.append(f"{label}：登记在这里的「{name}」没有出现（ui_surfaces.json）")
    if dark is None:
        size = page.viewport_size
        dark = (size["width"], size["height"]) not in (MAC_SIZES["mac"], TOUCH_SIZES["ipad-portrait"])
    if dark:
        page.emulate_media(color_scheme="dark")
        page.evaluate(FRAMES)
        page.evaluate(RECOLOURED)
        problems += look(page, f"{label}-dark", shoot=bool(os.environ.get("WB_DARK_SHOTS")))
        page.emulate_media(color_scheme="light")
        page.evaluate(RECOLOURED)
    return problems


def closes(page, opener, sel, outside, label):
    """``opener()`` 打开的 ``sel`` 能按 Esc 关上，也能点 ``outside``（窗口坐标）关上。"""
    problems = []
    for how in ("Escape", "outside"):
        opener()
        page.wait_for_selector(sel)
        if how == "Escape":
            page.keyboard.press("Escape")
        else:
            page.mouse.click(*outside)
        try:
            page.wait_for_selector(sel, state="detached", timeout=2000)
        except Exception:  # noqa: BLE001 — 没关上就是这一条的结论，记下来往下查
            problems.append(f"{label}：{sel} {'按 Esc' if how == 'Escape' else '点外面'}关不上")
            page.keyboard.press("Escape")
    return problems


class Tour:
    """在一个页面里连着摆几个状态：``tour("名字")`` 检查一个，问题攒着，``done()`` 时一起报。"""

    def __init__(self, page, prefix, dark=None):
        self.page, self.prefix, self.dark, self.problems = page, prefix, dark, []

    def __call__(self, label):
        self.problems += check(self.page, f"{self.prefix}-{label}", self.dark)

    def closes(self, opener, sel, outside):
        self.problems += closes(self.page, opener, sel, outside, self.prefix)

    def done(self):
        assert not self.problems, "\n".join(self.problems)


def mac_window(browser, port, size, joined=True, **info):
    """Mac 应用的窗口：页面里有本地接口（pywebview），``info`` 盖住它报的那几项。

    ``joined=False``：不等白板读进来（读不全的白板一直不会）。
    """
    page = new_page(browser, viewport=size)
    known = {
        "native": True,
        "version": "1.3.0",
        "packaged": True,
        "hostname": "MacBook.local",
        "port": port,
        "urls": [f"http://127.0.0.1:{port}/"],
        "data_dir": "/Users/me/Documents/白板",
        "remote_permissions": {"manage": True, "settings": False, "clear": False, "export": True},
        "apps": [],
        **info,
    }
    page.add_init_script(
        arriving_late(
            f"window.pywebview = {{ api: {{ info: async () => ({json.dumps(known)}), set_remote_permission: async () => ({{}}) }} }};"
        )
    )
    page.goto(f"http://127.0.0.1:{port}/?role=mac&window=inset")
    if joined:
        wait_online(page)
        page.wait_for_function("() => __t.nativeReady()", timeout=15000)
    return page
