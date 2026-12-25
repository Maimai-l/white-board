"""iPad 外壳的输入来源（docs/ipad-shell.md 第 5～7 节）。

真的外壳是 iPad 上的原生应用，这里用页面里的 ``window.whiteboardShell`` 直接
模拟它：握手、按 5.1 节的格式送采样，看网页是不是把它们当成 Pencil 的输入。
"""

from __future__ import annotations

import pytest

from e2e.more import more_checked
from e2e.support import (
    FIRE,
    IPAD_UA,
    app_constant,
    enable_pk_picker,
    new_page,
    open_pages,
    pick_pixel_eraser,
    stroke_count,
    view,
    wait_page_ms,
    wait_still,
    wait_strokes,
)

# 外壳这一笔多久没送采样就算断流，网页改用 Safari 的 pen 事件（shell-fallback.js）
SHELL_STALL_MS = app_constant("packages/inksync/inksync/web/shell-fallback.js", "SHELL_STALL_MS")

HELLO = "(info) => whiteboardShell.hello(info)"
ACTIVE = {"shellVersion": "1.3.0", "bridge": 1, "active": True}

# 按 5.1 节的格式造一笔：坐标带小数，时间是秒，一批里有若干个真实采样和一段预测。
# 每个采样都等着力度更新（est / ui），更新在后面几批里才到。
SHELL_STROKE = """
([id, x0, y0, dx, dy, count, perBatch]) => {
  const fmax = 4.1666666667;
  const batches = [];
  let ui = id * 1000;
  let t = 5321.0412;
  const pending = [];
  for (let i = 0; i < count; i += perBatch) {
    const samples = [];
    for (let k = i; k < Math.min(count, i + perBatch); k++) {
      const ph = k === 0 ? 'down' : k === count - 1 ? 'up' : 'move';
      samples.push({
        id, ph, k: 'real', t, x: x0 + dx * k + 0.37, y: y0 + dy * k + 0.61,
        f: ph === 'up' ? 0 : 1.2 + 0.01 * k, fmax, alt: 0.95, az: 2.21,
        est: ph === 'up' ? [] : ['force'], ui: ph === 'up' ? null : ui,
      });
      if (ph !== 'up') pending.push(ui);
      ui += 1;
      t += 1 / 240;
    }
    const last = samples[samples.length - 1];
    // 更新比采样晚两批才到：最后两批的更新会落在抬笔之后
    const updates = pending.splice(0, Math.max(0, pending.length - 2 * perBatch))
      .map((u) => ({ ui: u, f: 1.9, alt: 0.95, az: 2.21 }));
    const pred = last.ph === 'up' ? null : { id, samples: [1, 2, 3].map((j) => ({
      t: last.t + j / 240, x: last.x + dx * j, y: last.y + dy * j, f: 1.2, fmax, alt: 0.95, az: 2.21,
    })) };
    batches.push({ bridge: 1, samples, pred, updates });
  }
  batches.push({ bridge: 1, samples: [], pred: null,
                 updates: pending.map((u) => ({ ui: u, f: 1.9, alt: 0.95, az: 2.21 })) });
  return batches;
}
"""


def shell_batches(page, stroke_id=1, x0=300, y0=300, dx=3, dy=2, count=40, per_batch=4):
    return page.evaluate(SHELL_STROKE, [stroke_id, x0, y0, dx, dy, count, per_batch])


def send(page, batches):
    page.evaluate("(batches) => { for (const b of batches) whiteboardShell.receive(b); }", batches)


# 外壳 50 毫秒没送采样就算断流，网页改用 Safari 的事件。要测「没有断流」的，这几步之间一毫秒都不能花：
# 分几次调用的话，机器一忙就过了 50 毫秒，走的是另一条路。所以在一次调用里做完，这期间页面的钟停着。
AT_ONCE = (
    """(steps) => {
  const now = performance.now();
  performance.now = () => now;
  try {
    const fire = %s;
    const feed = ([type, clientX, clientY, t]) => __t.feed(type, __t.sample(0, 0, {
      clientX, clientY, pointerId: 7, pressure: 0.3, tiltX: 0, tiltY: 0,
      timeStamp: 1000 + t, getCoalescedEvents: () => [] }));
    for (const [what, arg] of steps) {
      if (what === 'fire') fire(arg);
      else if (what === 'feed') feed(arg);
      else for (const batch of arg) whiteboardShell.receive(batch);
    }
    return __t.writing();
  } finally {
    delete performance.now;
  }
}"""
    % FIRE
)


def test_web_page_says_hello_to_the_shell(browser, server):
    """在外壳里（有 messageHandlers.whiteboard）时，页面加载后发出握手。"""
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.add_init_script(
        """
        window.__sent = [];
        window.webkit = { messageHandlers: { whiteboard: { postMessage: (m) => window.__sent.push(m) } } };
        """
    )
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    # 握手只发一次；页面还会发别的命令（例如 scribbleOff，见 test_text.py），这里只看握手
    hellos = "() => window.__sent.filter((m) => m.type === 'hello')"
    page.wait_for_function(f"() => ({hellos})().length > 0")
    assert page.evaluate(hellos) == [{"type": "hello", "bridge": [1, 1]}]
    assert page.evaluate("() => __t.penSource()") == "browser"

    page.evaluate(HELLO, ACTIVE)
    assert page.evaluate("() => __t.penSource()") == "shell"
    assert page.evaluate("() => __t.shellReport().version") == "1.3.0"
    page.context.close()


def test_incompatible_bridge_keeps_the_browser_source(browser, server):
    """外壳的接口版本不在网页认得的范围里：不切过去，Pencil 照旧走指针事件。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, {"shellVersion": "9.0.0", "bridge": 99, "active": True})
    assert ipad.evaluate("() => __t.penSource()") == "browser"
    ipad.evaluate(FIRE, ["pointerdown", 300, 300, "pen", 1, 0.5])
    ipad.evaluate(FIRE, ["pointermove", 340, 330, "pen", 1, 0.5])
    ipad.evaluate(FIRE, ["pointerup", 360, 340, "pen", 1, 0])
    assert stroke_count(ipad) == 1
    mac.close()
    ipad.close()


def test_shell_samples_draw_and_safari_pen_events_are_ignored(browser, server):
    """外壳处于 active 时，笔画来自外壳的采样；Safari 自己的 pen 事件不参与书写。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    batches = shell_batches(ipad)
    # 同一笔 Safari 也会发 pen 事件（整数坐标）：只拿来比对，不能再画出第二笔。
    # 直接交给处理函数（和回放一样），时间戳才能照真机那样与采样对齐：
    # 第 3 个采样在落笔之后 12.5 ms
    ipad.evaluate(
        AT_ONCE,
        [
            ["feed", ["down", 300, 301, 0]],
            ["feed", ["move", 309, 307, 12.5]],
            ["shell", batches],
            ["feed", ["up", 309, 307, 12.5]],
        ],
    )
    wait_strokes(ipad, 1)
    wait_strokes(mac, 1)

    stroke = ipad.evaluate("() => __t.strokes()[0]")
    xs = stroke["p"][0::3]
    # 坐标带小数，原样进了笔画
    expected = ipad.evaluate("() => __t.toBoard(300.37, 300.61)")
    assert [xs[0], stroke["p"][1]] == pytest.approx(expected)
    assert any(abs(x - round(x)) > 1e-3 for x in xs)
    report = ipad.evaluate("() => __t.shellReport()")
    assert report["perSecond"] >= 30 and report["movesPerSecond"] >= 30
    # 坐标偏差：Safari 报的是同一批采样取整之后的样子。
    # (300.37, 300.61) 对 (300, 301)，(309.37, 306.61) 对 (309, 307)
    assert report["offset"] == pytest.approx(0.39)
    assert report["offsetFrom"] == 3
    mac.close()
    ipad.close()


def test_estimated_force_updates_fix_the_open_stroke_only(browser, server):
    """力度更新：还没提交的那一笔就地修正，抬笔之后才到的不再改这一笔，记个数。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    batches = shell_batches(ipad, count=24, per_batch=4)
    # 不带更新的同一笔，作对照
    plain = [{**b, "updates": []} for b in batches]
    send(ipad, plain)
    wait_strokes(ipad, 1)
    send(
        ipad,
        [
            {
                **b,
                "samples": [{**s, "id": 2, "ui": s["ui"] and s["ui"] + 50000} for s in b["samples"]],
                "pred": None,
                "updates": [{**u, "ui": u["ui"] + 50000} for u in b["updates"]],
            }
            for b in batches
        ],
    )
    wait_strokes(ipad, 2)
    first, second = ipad.evaluate("() => __t.strokes().map((s) => s.p)")
    assert len(first) == len(second)
    # 力度都改大了。最后几个的更新在抬笔之后才到，按最后收到的力度算，和前面接得上
    assert all(b > a for a, b in zip(first[2::3], second[2::3]))
    steps = [abs(b - a) for a, b in zip(second[2::3], second[5::3])]
    gap = max(second[2::3]) - min(first[2::3])  # 两种力度之间差多少；平滑每个采样走四分之一
    assert max(steps) <= gap / 4 + 1e-6, f"改过的和没改过的点之间差了一截：{steps}"
    report = ipad.evaluate("() => __t.shellReport()")
    assert report["forceFixed"] > 0
    assert report["forceTooLate"] > 0
    mac.close()
    ipad.close()


def test_prediction_is_drawn_live_but_never_stored(browser, server):
    """预测采样只画在实时层上：实时层那一笔比真实的长，提交的笔画里没有预测点。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    batches = shell_batches(ipad, count=20, per_batch=4)
    send(ipad, batches[:3])
    live = ipad.evaluate("() => __t.liveStroke()")
    assert live["shown"] == live["written"] + 3, "三个预测点接在后面"
    send(ipad, batches[3:])
    wait_strokes(ipad, 1)
    xs = ipad.evaluate("() => __t.strokes()[0].p.filter((_, i) => i % 3 === 0)")
    last = ipad.evaluate("() => __t.toBoard(300.37 + 3 * 19, 0)")[0]
    assert max(xs) <= last + 1e-6
    mac.close()
    ipad.close()


def test_shell_pencil_on_the_toolbar_does_not_draw(browser, server):
    """外壳的采样落在界面控件上：整次落笔都不管，由控件自己的点击处理。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    box = ipad.locator('button[aria-label="橡皮擦"]').bounding_box()
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    send(ipad, shell_batches(ipad, x0=x, y0=y, dx=0.2, dy=0.1, count=6, per_batch=2))
    # 外壳的采样是同步处理的，最后一批里就有抬笔：要落笔的话这时已经提交了
    assert stroke_count(ipad) == 0
    assert not ipad.evaluate("() => __t.writing()")
    mac.close()
    ipad.close()


def test_palm_is_ignored_while_the_shell_pencil_writes(browser, server):
    """手掌屏蔽照样生效：外壳的笔正在写，手指落下不画、不拖动画布。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    batches = shell_batches(ipad, count=20, per_batch=4)
    send(ipad, batches[:2])
    before = view(ipad)
    ipad.evaluate(FIRE, ["pointerdown", 600, 500, "touch", 30, 0])
    ipad.evaluate(FIRE, ["pointermove", 660, 560, "touch", 30, 0])
    ipad.evaluate(FIRE, ["pointerup", 660, 560, "touch", 30, 0])
    send(ipad, batches[2:])
    wait_strokes(ipad, 1)
    assert view(ipad) == before
    mac.close()
    ipad.close()


def test_shell_recording_replays_exactly(browser, server):
    """验收标准 A4：外壳来源的录像回放之后与 ``after`` 完全一致。

    做法和 test_recorder_replays_an_erase_exactly 相同：录一段，恢复成 before，
    按时序喂回去，板上剩下的笔画要一模一样。这里一笔写、一笔像素橡皮擦，
    还混着 Safari 自己的 pen 事件和抬笔之后才到的力度更新。
    """
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    ipad.evaluate("() => __t.record('外壳')")
    ipad.evaluate(FIRE, ["pointerdown", 300, 301, "pen", 7, 0.3])
    send(ipad, shell_batches(ipad, stroke_id=1, count=40))
    ipad.evaluate(FIRE, ["pointerup", 417, 379, "pen", 7, 0])
    wait_strokes(ipad, 1)
    pick_pixel_eraser(ipad)
    send(ipad, shell_batches(ipad, stroke_id=2, x0=350, y0=250, dx=0.5, dy=6, count=24))
    data = ipad.evaluate("() => __t.stopRecording()")

    assert data["source"] == "shell"
    assert data["shell"] == {"version": "1.3.0", "bridge": 1}
    kinds = {e["type"] for e in data["events"]}
    assert "shell" in kinds and "pointerdown" in kinds
    # 录的是原始采样：5.1 节的字段原样保留，坐标带小数（验收标准 A2）
    first = next(e for e in data["events"] if e["type"] == "shell")
    sample = first["batch"]["samples"][0]
    assert set(sample) >= {"id", "ph", "k", "t", "x", "y", "f", "fmax", "alt", "az", "est", "ui"}
    assert sample["x"] != int(sample["x"])
    after = data["after"]
    assert len(after) >= 1 and any(s.get("m") for s in after), "橡皮那一笔应该留下遮罩"

    replayed = ipad.evaluate("(data) => __t.replay(data)", data)
    assert replayed == after
    # 回放完恢复原来的输入来源
    assert ipad.evaluate("() => __t.penSource()") == "shell"
    mac.close()
    ipad.close()


def test_stroke_is_closed_when_the_shell_never_sends_up(browser, server):
    """外壳的采样中途断了、一直没有 up：Safari 报了抬笔之后，网页替它收尾。

    0.9.43 的录像 20260927-211825 就是这样：每一笔只收到落笔后约 30 ms 的采样。
    不收尾的话这一笔一直开着，手掌屏蔽一直生效，手指的平移和缩放全部失灵。
    """
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    batches = shell_batches(ipad, count=40, per_batch=4)
    # 网页 150 ms 后就会替外壳收尾，所以抬笔之后还开着也在同一次调用里看
    still_open = ipad.evaluate(
        AT_ONCE,
        [
            ["fire", ["pointerdown", 300, 301, "pen", 7, 0.3]],
            ["shell", batches[:3]],  # 之后外壳再没送过采样
            ["fire", ["pointermove", 360, 340, "pen", 7, 0.3]],
            ["fire", ["pointerup", 417, 379, "pen", 7, 0]],
        ],
    )
    assert still_open
    wait_strokes(ipad, 1, timeout=2000)
    assert not ipad.evaluate("() => __t.writing()")
    assert ipad.evaluate("() => __t.shellReport().closedByPage") == 1

    # 外壳后来又送来这一笔的采样：不能再开出一笔
    send(ipad, batches[3:])
    assert stroke_count(ipad) == 1

    # 手指照常平移（等过手掌屏蔽的 500 ms）
    ipad.wait_for_function("() => !__t.palmGuarded()")
    before = view(ipad)
    ipad.evaluate(FIRE, ["pointerdown", 600, 500, "touch", 30, 0])
    ipad.evaluate(FIRE, ["pointermove", 660, 560, "touch", 30, 0])
    ipad.evaluate(FIRE, ["pointerup", 660, 560, "touch", 30, 0])
    after = view(ipad)
    assert after != before
    mac.close()
    ipad.close()


def test_closing_an_orphan_stroke_is_recorded_and_replays(browser, server):
    """替外壳收尾的那一批也进录像，回放结果与 after 一致。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    ipad.evaluate("() => __t.record('断笔')")
    ipad.evaluate(FIRE, ["pointerdown", 300, 301, "pen", 7, 0.3])
    send(ipad, shell_batches(ipad, count=40, per_batch=4)[:3])
    ipad.evaluate(FIRE, ["pointerup", 417, 379, "pen", 7, 0])
    wait_strokes(ipad, 1, timeout=2000)
    data = ipad.evaluate("() => __t.stopRecording()")
    assert any(e["type"] == "shell" and e["batch"].get("orphan") for e in data["events"])
    replayed = ipad.evaluate("(data) => __t.replay(data)", data)
    assert replayed == data["after"]
    mac.close()
    ipad.close()


def test_safari_pen_events_finish_a_stalled_shell_stroke(browser, server):
    """外壳断流（0.9.43 的外壳就是这样）：用 Safari 自己的 pen 事件把这一笔画完。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    batches = shell_batches(ipad, count=40, per_batch=4)
    ipad.evaluate(FIRE, ["pointerdown", 300, 301, "pen", 7, 0.3])
    send(ipad, batches[:2])
    # 外壳之后再没送过采样：断流是按时间判的，只能等够 SHELL_STALL_MS
    wait_page_ms(ipad, SHELL_STALL_MS)
    for i in range(1, 11):
        ipad.evaluate(FIRE, ["pointermove", 324 + 10 * i, 316 + 5 * i, "pen", 7, 0.3])
    ipad.evaluate(FIRE, ["pointerup", 440, 370, "pen", 7, 0])
    wait_strokes(ipad, 1, timeout=1000)
    stroke = ipad.evaluate("() => __t.strokes()[0].p")
    end = ipad.evaluate("() => __t.toBoard(440, 370)")
    assert stroke[-3:-1] == pytest.approx(end), "笔画一直画到 Safari 报的抬笔位置"
    report = ipad.evaluate("() => __t.shellReport()")
    assert report["fromSafari"] == 11
    assert report["closedByPage"] == 1
    send(ipad, batches[2:])
    assert stroke_count(ipad) == 1
    assert not ipad.evaluate("() => __t.writing()")
    mac.close()
    ipad.close()


def test_safari_pen_events_draw_when_the_shell_sends_nothing(browser, server):
    """外壳整笔一个采样都没送：由 Safari 的 pen 事件起笔、画完；点一下也留下一点。

    外壳的采样到得晚了，也不能再开出第二笔。
    """
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    ipad.evaluate(FIRE, ["pointerdown", 300, 300, "pen", 7, 0.3])
    # 「落笔一阵了，外壳还一个采样都没送」是按时间判的，只能等够 SHELL_STALL_MS
    wait_page_ms(ipad, SHELL_STALL_MS)
    for i in range(1, 11):
        ipad.evaluate(FIRE, ["pointermove", 300 + 12 * i, 300 + 6 * i, "pen", 7, 0.3])
    ipad.evaluate(FIRE, ["pointerup", 420, 360, "pen", 7, 0])
    wait_strokes(ipad, 1, timeout=1000)
    assert not ipad.evaluate("() => __t.writing()")
    # 中间那些点也都在，不只是落笔到抬笔的一条直线
    assert ipad.evaluate("() => __t.strokes()[0].p.length / 3") >= 10
    # 外壳这一笔的采样后来才到
    send(ipad, shell_batches(ipad, stroke_id=5, x0=299.63, y0=299.39, count=12, per_batch=4))
    assert stroke_count(ipad) == 1

    # 点一下就抬起
    ipad.evaluate(FIRE, ["pointerdown", 600, 500, "pen", 8, 0.3])
    ipad.evaluate(FIRE, ["pointerup", 600, 500, "pen", 8, 0])
    wait_strokes(ipad, 2, timeout=1000)
    mac.close()
    ipad.close()


def picker_settings(page):
    """面板里能改的几样设置。看开关要打开「更多」，所以只在开头和最后看。"""
    switches = {label: more_checked(page, label) for label in ("自动最小化", "用手指绘图")}
    return {**switches, "橡皮": page.evaluate("() => __t.eraserMode()")}


@pytest.mark.parametrize("panel", ["width", "more", "eraser"])
def test_a_closed_picker_panel_does_not_block_the_pencil(browser, server, panel):
    """笔具盘的面板关上之后，原来那块地方照常能写。

    面板关上只是变透明，内容、大小和位置都还在。样式曾经无条件地让它吃事件，
    于是它一直挡在上次打开的位置：外壳的落笔在那里被判成「落在界面控件上」整笔丢掉，
    Safari 的事件也被它接走，还会点中看不见的按钮。真机上表现为笔具盘上方固定一块
    写不上字，橡皮也会被悄悄从对象模式切成像素模式。
    """
    mac, ipad = open_pages(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    ipad.evaluate(HELLO, ACTIVE)
    before = picker_settings(ipad)
    if panel == "eraser":
        # 橡皮的面板里是对象 / 像素二选一：关上之后不能再被笔误点切换
        ipad.click('#pk-host [data-tool="eraser"]')
        ipad.wait_for_function("() => __t.tool() === 'eraser'")
        ipad.click('#pk-host [data-tool="eraser"]')
        ipad.wait_for_selector("#pk-host .pk-pop[data-open]")
        ipad.click('#pk-host [data-tool="pen"]')  # 换回钢笔，面板跟着关上
        assert ipad.evaluate("() => __t.tool()") == "pen"
    else:
        opener = '#pk-host [data-tool="pen"]' if panel == "width" else "#pk-host button[data-act='more']"
        ipad.click(opener)
        ipad.wait_for_selector("#pk-host .pk-pop[data-open]")
        ipad.click(opener)  # 再点一次关上
    ipad.wait_for_function("() => !document.querySelector('#pk-host .pk-pop[data-open]')")
    wait_still(ipad, "#pk-host .pk-pop")  # 等淡出走完
    x, y = ipad.evaluate(
        "() => { const r = document.querySelector('#pk-host .pk-pop').getBoundingClientRect();"
        " return [r.left + r.width / 2, r.top + r.height / 2]; }"
    )
    # 面板确实还留在那里（有尺寸），但命中的是画布
    assert ipad.evaluate("() => document.querySelector('#pk-host .pk-pop').getBoundingClientRect().width") > 0
    assert ipad.evaluate("([x, y]) => document.elementFromPoint(x, y).closest('#stage') !== null", [x, y])

    send(ipad, shell_batches(ipad, stroke_id=31, x0=x - 40, y0=y, dx=2, dy=0, count=40))
    wait_strokes(ipad, 1)
    wait_strokes(mac, 1)

    # 在那块地方点几下（Safari 的点击）：碰不到看不见的按钮，设置不会被悄悄改掉
    for px in range(-120, 121, 20):
        ipad.mouse.click(x + px, y)
    assert picker_settings(ipad) == before
    mac.close()
    ipad.close()


# 真机上力度比坐标晚约 25 ms 才到：采样先带着六个采样之前的力度，更新到了才是它自己的。
# 这一笔先用力再逐渐放轻，所以更新总是把力度改小。
LAGGING_STROKE = """
([id, count]) => {
  const fmax = 4.1666666667, lag = 6;
  const force = (k) => 2.0 * Math.min(1, (k + 1) / 12) * (k < 24 ? 1 : 1 - 0.8 * (k - 24) / (count - 24));
  const point = (k) => ({ alt: 0.95, az: 2.21, f: force(k) });
  const batches = [];
  for (let k = 0; k < count; k++) {
    const up = k === count - 1;
    const sample = {
      id, ph: k === 0 ? 'down' : up ? 'up' : 'move', k: 'real', t: 100 + k / 240, fmax,
      x: 300.4 + 6 * k, y: 300.6, ...point(Math.max(0, k - lag)),
      est: up ? [] : ['force'], ui: up ? null : id * 1000 + k,
    };
    if (up) sample.f = 0;
    const updates = k >= lag ? [{ ui: id * 1000 + k - lag, ...point(k - lag) }] : [];
    batches.push({ bridge: 1, samples: [sample], pred: null, updates });
  }
  return batches;
}
"""


def test_a_line_eases_off_without_a_bump_where_the_corrected_force_ends(browser, server):
    """越写越轻的一笔，粗细一路变细，不会在快写完的地方突然变粗。

    用户报的「毛刺」：每一笔最后几个采样的力度更新在抬笔之后才到，前面的点改小了，
    后面的点还接着改之前的力度往下算，中间就粗出一截。
    """
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)
    send(ipad, ipad.evaluate(LAGGING_STROKE, [1, 60]))
    wait_strokes(ipad, 1)
    wait_strokes(mac, 1)
    for page in (ipad, mac):
        force = page.evaluate("() => __t.strokes()[0].p.filter((_, i) => i % 3 === 2)")
        peak = force.index(max(force))
        assert peak < 40, f"最粗的地方应该在放轻之前：第 {peak} 个点，共 {len(force)} 个"
        rises = [(i, a, b) for i, (a, b) in enumerate(zip(force[peak:], force[peak + 1 :]), peak) if b > a + 1e-6]
        assert not rises, f"变细的途中又变粗：{rises}"
    report = ipad.evaluate("() => __t.shellReport()")
    assert report["forceFixed"] > 0 and report["forceTooLate"] > 0
    mac.close()
    ipad.close()


def test_a_correction_for_a_sample_without_a_point_still_counts(browser, server):
    """慢慢写时有的采样挨得太近，不单独落点；它们的力度更新照样算进后面的点。"""
    mac, ipad = open_pages(browser, server.port)
    ipad.evaluate(HELLO, ACTIVE)

    def slow(stroke_id, corrected):
        # 每个采样只走 0.5 像素：三个里最多落一个点。更新和采样一起说同一个力度，或者先估低再改高
        batches = []
        for k in range(60):
            phase = "down" if k == 0 else "up" if k == 59 else "move"
            true = {"f": 2.0, "alt": 0.95, "az": 2.21}
            sample = {"id": stroke_id, "ph": phase, "k": "real", "t": 50 * stroke_id + k / 240, "fmax": 4.0,
                      "x": 300 + 0.5 * k, "y": 300 + 60 * stroke_id, **true,
                      "est": ["force"], "ui": stroke_id * 1000 + k}  # fmt: skip
            if corrected and phase != "up":
                sample["f"] = 0.4
            updates = [{"ui": stroke_id * 1000 + k, **true}] if corrected and phase != "up" else []
            batches.append({"bridge": 1, "samples": [sample], "pred": None, "updates": updates})
        return batches

    send(ipad, slow(1, False))
    send(ipad, slow(2, True))
    wait_strokes(ipad, 2)
    first, second = ipad.evaluate("() => __t.strokes().map((s) => s.p.filter((_, i) => i % 3 === 2))")
    assert second == pytest.approx(first), "更新都赶上了，结果应该和一开始就报对一样"
    mac.close()
    ipad.close()
