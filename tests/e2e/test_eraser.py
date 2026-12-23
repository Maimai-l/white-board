"""橡皮：对象橡皮整笔删、像素橡皮记遮罩，以及擦除的同步、撤销、性能和手感。

不用开浏览器的部分（半径曲线、切分几何、命中判定）在 tests/js/eraser.test.mjs。
"""

from __future__ import annotations

import json

import pytest

from e2e.support import (
    draw,
    mask_chains,
    open_pages,
    open_touch,
    pick_pixel_eraser,
    reload,
    stroke_count,
    wait_seq,
    wait_strokes,
)

LINE = [(200 + i * 20, 400) for i in range(30)]  # 一条横线

# 像素橡皮多粗由笔身和屏幕的夹角决定（input-erase.js 的 ERASER_CURVE）：要半径 r，笔压到多少度
TILT = {5: 76.67, 6: 74, 9: 36.84, 12: 36.19, 16: 35.32, 24: 32.71, 25: 32.35}

# 笔身 deg 度时在 (x, y) 按一下，看橡皮那个圈有多大（白板坐标的半径），马上抬起
CIRCLE = """([x, y, deg]) => {
  const init = { pointerId: 4, altitudeAngle: (deg * Math.PI) / 180, azimuthAngle: 0.8 };
  __t.fire('pointerdown', x, y, init);
  const radius = __t.eraserCircle();
  __t.fire('pointerup', x, y, init);
  return radius;
}"""

# 板上只放一条横着的长笔画（白板坐标，从 0 到 length，粗 w），改动不发出去
ONE_LINE = """([id, w, length]) => {
  const p = [];
  for (let x = 0; x <= length; x += 10) p.push(x, 0, 1);
  __t.putStrokes([{ id, tool: 'pen', color: '#1b1b1f', w, p, n: 0 }]);
}"""


def circle(page, deg, at=(500, 400)):
    return page.evaluate(CIRCLE, [*at, deg])


def pen_along(page, points, radius):
    """拿笔沿着白板坐标里的 ``points`` 擦一遍，笔压到像素橡皮的半径正好是 ``radius``。"""
    page.evaluate("([points, tilt]) => __t.penAlong(points, tilt)", [points, TILT[radius]])


def pick_object_eraser(page):
    """橡皮已经选着：在面板里换回对象橡皮。"""
    page.click('button[title="颜色与粗细"]')
    page.click(".popover .seg button:nth-child(1)")
    page.keyboard.press("Escape")


def test_eraser_panel_offers_only_the_two_modes(browser, server):
    """橡皮的面板里只有模式二选一，没有粗细那一排：粗细由笔身倾角决定。"""
    ipad = open_touch(browser, server.port)
    ipad.click('button[aria-label="橡皮擦"]')
    ipad.click('button[title="颜色与粗细"]')
    assert ipad.locator(".popover .seg button").count() == 2
    assert ipad.locator(".popover .width-opt").count() == 0
    ipad.keyboard.press("Escape")

    # 曲线本身在 tests/js/eraser.test.mjs 里对照实测；这里只看它确实接到了输入上
    assert circle(ipad, 15) == 3
    pick_pixel_eraser(ipad)
    assert circle(ipad, 15) * 2 > 78
    assert circle(ipad, 88) * 2 < 8


def test_pixel_eraser_severs_without_splitting(browser, server):
    """像素橡皮横穿一条笔画：视觉上断成两截，但仍然是同一条笔画，只是多了遮罩。

    断开是遮罩把它截断的结果，不是另一种模式——原生也是这样，断开之后两段各自
    还带着自己的遮罩。撤销把遮罩收回去。
    """
    mac, ipad = open_pages(browser, server.port)
    draw(ipad, LINE)
    wait_strokes(mac, 1)
    original = ipad.evaluate("() => __t.strokes()[0].id")

    pick_pixel_eraser(ipad)
    draw(ipad, [(400, 380), (400, 400), (400, 420)])  # 从线的正中间竖着划过去

    ipad.wait_for_function(mask_chains("> 0"), arg=[original])
    mac.wait_for_function(mask_chains("> 0"), arg=[original])  # 对端也收到了
    assert stroke_count(ipad) == 1  # 没被拆成两条

    # 墨迹真的断了：沿中心线采样，橡皮走过的那一小段不许有墨
    gaps = ipad.evaluate(
        """() => {
          const s = __t.strokes()[0];
          const { canvas, bounds, data } = __t.render();
          const y = Math.round(s.p[1] - bounds.y0);
          const runs = [];
          let start = null;
          for (let x = 0; x < canvas.width; x++) {
            const on = data[(y * canvas.width + x) * 4 + 3] > 127;
            if (!on && start === null) start = x;
            if (on && start !== null) { runs.push(x - start); start = null; }
          }
          return runs.filter((n) => n > 2);
        }"""
    )
    assert len(gaps) == 1, gaps  # 中间正好一个缺口

    ipad.click('button[aria-label="撤销"]')
    ipad.wait_for_function(mask_chains("=== 0"), arg=[original])
    mac.wait_for_function(mask_chains("=== 0"), arg=[original])
    assert ipad.evaluate("() => __t.strokes()[0].id") == original


def test_object_eraser_still_deletes_whole_strokes(browser, server):
    """对象橡皮擦是默认的那一种，碰到哪一笔整笔删掉。"""
    mac, ipad = open_pages(browser, server.port)
    draw(ipad, LINE)
    wait_strokes(mac, 1)
    assert ipad.evaluate("() => __t.eraserMode()") == "object"

    ipad.click('button[aria-label="橡皮擦"]')
    draw(ipad, [(400, 380), (400, 400), (400, 420)])
    wait_strokes(ipad, 0)
    wait_strokes(mac, 0)


@pytest.mark.webkit
def test_bite_syncs_and_undoes(browser, server):
    """啃出来的遮罩要同步到对端，撤销要把它收回去。"""
    mac, ipad = open_pages(browser, server.port)
    # 最粗的马克笔画一条：笔尖那么大的橡皮切不断它，只能啃
    ipad.click('button[aria-label="马克笔"]')
    ipad.click('button[title="颜色与粗细"]')
    ipad.click('.popover .width-opt[title="极粗"]')
    ipad.keyboard.press("Escape")
    draw(ipad, [(200 + i * 20, 400) for i in range(20)], pressure=1.0)
    wait_strokes(mac, 1)
    ident = ipad.evaluate("() => __t.strokes()[0].id")
    half = ipad.evaluate("() => __t.strokes()[0].w / 2")
    assert half > 8, half  # 确实比橡皮尖（半径 3）粗得多

    pick_pixel_eraser(ipad)
    # 沿上沿削一道：贴着笔画边缘走，够不到中心线
    edge = 400 - int(half) + 2
    draw(ipad, [(300, edge), (400, edge), (500, edge)])

    ipad.wait_for_function(mask_chains("> 0"), arg=[ident])
    mac.wait_for_function(mask_chains("> 0"), arg=[ident])  # 对端也收到了
    assert stroke_count(ipad) == 1  # 没被切断

    ipad.click('button[aria-label="撤销"]')
    ipad.wait_for_function(mask_chains("=== 0"), arg=[ident])
    mac.wait_for_function(mask_chains("=== 0"), arg=[ident])
    ipad.click('button[aria-label="重做"]')
    ipad.wait_for_function(mask_chains("> 0"), arg=[ident])


# ----------------------------------------------------------------- 尺寸


def test_eraser_size_is_fixed_on_screen(browser, server):
    """橡皮的尺寸恒定在屏幕上：放大等于擦得更细，而不是橡皮跟着变大。

    以前 eraserRadius 的返回值被直接当世界坐标用，放到 8 倍时最粗的 45 在屏幕上
    是 360 px，而且放大完全不提高擦除精度。
    """
    ipad = open_touch(browser, server.port)
    ipad.click('button[aria-label="橡皮擦"]')
    # 对象橡皮：离一条细线多远点一下还删得掉它（白板坐标），二分着找
    reach = """([zoom]) => {
      __t.lookAt(0, 0, zoom);
      let near = 0, far = 20;
      for (let i = 0; i < 14; i++) {
        const y = (near + far) / 2;
        __t.putStrokes([{ id: 'thin', tool: 'pen', color: '#000', w: 2, p: [-50, 0, 1, 50, 0, 1], n: 1 }]);
        __t.penAlong([[0, y], [0, y]], 60);
        if (__t.strokeCount() === 0) near = y; else far = y;
      }
      return near;
    }"""
    # 够得着的距离 = 线的半宽 + 橡皮半径；半宽一样，差的就是半径：屏幕上 3 像素，放大 4 倍时只剩四分之一
    assert ipad.evaluate(reach, [1]) - ipad.evaluate(reach, [4]) == pytest.approx(3 - 3 / 4, abs=0.01)
    circles = []
    for zoom in (1, 4):
        ipad.evaluate("(zoom) => __t.lookAt(0, 0, zoom)", zoom)
        circles.append(circle(ipad, 60))
    # 世界半径随缩放反比变化，屏幕上看到的那个圈大小不变
    assert abs(circles[1] - circles[0] / 4) < 1e-6

    # 像素橡皮：光标圈和擦掉的那一道用的是同一个值
    pick_pixel_eraser(ipad)
    for zoom in (1, 4):
        ipad.evaluate("(zoom) => { __t.band(); __t.lookAt(0, -10, zoom); }", zoom)
        shown = circle(ipad, 60, at=(590, 410))
        [chain] = ipad.evaluate("() => __t.mask()")
        assert chain[0] == shown
        assert shown * zoom == pytest.approx(16.5 / 2)


def test_eraser_keeps_its_screen_size_at_every_zoom(browser, server):
    """橡皮在屏幕上恒定大小，放大缩小都按缩放等比换算到世界坐标。

    放大方向：同一个倾角在 zoom 1 和 zoom 2.02 下，原生印记在 drawing 坐标里差一倍。
    缩小方向：会话 c 里 zoom 0.25、倾角 10.4°，原生擦出来的垂直宽度是 322 个 drawing
    单位，乘回缩放是 80.5 个屏幕单位，倾角曲线在那里给的是 81。

    这里曾经有过一个「缩小不变粗」的下限，依据是 bench2 那次 zoom 0.25 下一个遮罩
    都没留下。会话 c 在同样的缩放下擦得很彻底，那次是整条橡皮没被记录下来。
    """
    ipad = open_touch(browser, server.port)
    pick_pixel_eraser(ipad)
    sizes = {}
    for zoom in (1, 2, 4, 0.5, 0.25):
        ipad.evaluate("(zoom) => __t.lookAt(0, 0, zoom)", zoom)
        sizes[zoom] = circle(ipad, 10.4)
    for zoom, size in sizes.items():
        assert size == pytest.approx(sizes[1] / zoom)
    assert sizes[0.25] * 2 * 0.25 == pytest.approx(81)


def test_eraser_width_follows_the_tilt_within_a_stroke(browser, server):
    """一笔之内改变笔身角度，擦除宽度跟着变，不用抬笔。

    宽度每个采样点按 ERASER_SMOOTH 向当前倾角对应的宽度靠拢一部分：从立着（60°）
    慢慢压到 20°，擦痕从笔尖那么细逐渐变到最粗，中间没有一下跳到位的台阶。
    光标圈同样跟着倾斜走。
    """
    ipad = open_touch(browser, server.port)
    radii = ipad.evaluate("""() => {
      __t.band();
      // 前 20 个采样立着（60°），之后 40 个采样里匀速压到 20°，最后 20 个停在 20°
      const deg = (k) => (k < 20 ? 60 : k < 60 ? 60 - (k - 20) : 20);
      const at = (k) => __t.sample(260 + k * 3, 400, {
        pointerId: 4, altitudeAngle: (deg(k) * Math.PI) / 180, azimuthAngle: 0.8 });
      const samples = [];
      for (let k = 0; k <= 80; k++) samples.push(at(k));
      __t.drive(samples);
      return __t.mask().map((c) => c[0]);
    }""")
    upright, flat = circle(ipad, 60), circle(ipad, 20)
    assert len(radii) > 1, radii
    # 笔一路往下压，宽度只增不减
    assert radii == sorted(radii), radii
    # 开头是立着的宽度，结尾到了压平的宽度
    assert abs(radii[0] - upright) / upright < 0.1, (radii[0], upright)
    assert abs(radii[-1] - flat) / flat < 0.1, (radii[-1], flat)
    assert radii[-1] > radii[0] * 3, radii
    # 逐步变化：曲线在 37°～35° 之间宽度翻倍，平滑之后相邻两段的比值也不超过 1.5
    steps = [b / a for a, b in zip(radii, radii[1:])]
    assert max(steps) < 1.5, steps
    assert circle(ipad, 80) < circle(ipad, 30), "光标圈要跟着倾斜走"


def test_the_stylus_erases_as_evenly_as_the_mouse(browser, server):
    """同一条路径、笔身角度不变时，笔擦出来的痕迹要和鼠标一样匀。

    鼠标那条路橡皮半径是写死的常数（没有倾斜可依据）。笔的粗细在一笔之内跟着
    倾角走（见 test_eraser_width_follows_the_tilt_within_a_stroke），但角度不变时
    宽度也不能变：读数换算成整度的 tiltX / tiltY 之后，平滑不能让半径来回漂。
    判据：两种输入都只攒出一条链、一个半径。
    """
    ipad = open_touch(browser, server.port)
    run = """([pen]) => {
      __t.band();
      // 笔身保持 50°，换算成整度的 tiltX / tiltY——真机就是这样报的
      const tiltX = Math.round(Math.atan(1 / Math.tan((50 * Math.PI) / 180)) * 180 / Math.PI);
      const extra = pen ? { pointerId: 6, tiltX, tiltY: 0 } : { pointerId: 6, pointerType: 'mouse' };
      const samples = [];
      for (let k = 0; k <= 60; k++) samples.push(__t.sample(260 + k * 3, 400, extra));
      __t.drive(samples);
      const m = __t.mask();
      return { chains: m.length, radii: [...new Set(m.map((c) => c[0]))] };
    }"""
    with_pen = ipad.evaluate(run, [True])
    with_mouse = ipad.evaluate(run, [False])
    for label, got in (("笔", with_pen), ("鼠标", with_mouse)):
        assert got["chains"] == 1, (label, got)
        assert len(got["radii"]) == 1, (label, got)
    # 粗细本来就该由倾角决定，所以两者的半径不必相等，只要各自匀
    assert with_pen["radii"][0] > 0 and with_mouse["radii"][0] > 0


# ----------------------------------------------------------------- 一次拖动


def test_eraser_reaches_where_the_pen_left_the_screen(browser, server):
    """抬笔那一下的位置也要擦掉。

    最后一个 pointermove 停在上一帧，笔离开屏幕之前还走了一段，这一段只有
    pointerup 里有。不补的话擦痕停在上一帧的位置，末端留下一道正好是橡皮直径宽
    的硬边，而笔真正压过的地方还留着墨。
    """
    ipad = open_touch(browser, server.port)
    draw(ipad, [(300, 200 + i * 6) for i in range(90)], pressure=0.9)
    wait_strokes(ipad, 1)
    sizes = "() => __t.maskSizes()"
    pen = "{ altitudeAngle: 0.9, azimuthAngle: 0.8, pointerId: %d }"

    pick_pixel_eraser(ipad)
    # 橡皮停在笔画左边，抬笔那一下才压到笔画上
    ipad.evaluate(f"""() => {{
      const init = {pen % 9};
      __t.fire('pointerdown', 180, 500, init);
      __t.fire('pointermove', 240, 500, init);
      __t.fire('pointermove', 280, 500, init);
    }}""")
    assert ipad.evaluate(sizes) == [0], "抬笔之前还没碰到笔画"
    ipad.evaluate(f"() => __t.fire('pointerup', 300, 500, {pen % 9})")
    assert ipad.evaluate(sizes)[0] > 0, "抬笔那一下压在笔画上，应该擦掉"

    # 取消不算抬笔：那一下不是用户抬的笔，位置不代表他想擦到哪
    before = ipad.evaluate(sizes)
    ipad.evaluate(f"""() => {{
      const init = {pen % 11};
      __t.fire('pointerdown', 180, 260, init);
      __t.fire('pointermove', 240, 260, init);
      __t.fire('pointercancel', 300, 260, {{ ...init, buttons: 0 }});
    }}""")
    assert ipad.evaluate(sizes) == before


def test_eraser_uses_every_coalesced_sample(browser, server):
    """一帧里的合并采样点橡皮要全吃掉，不能只取最后一个。

    iPad 上笔是 120Hz 而 pointermove 一帧才来一次，中间那些点都在
    getCoalescedEvents 里。只取最后一个等于把一帧里的一段曲线压成一条直线，
    擦得越快压得越狠，擦痕边上就出现一节一节的直棱。画线那边一直取全部的。

    判据是「一帧里五个点」和「五帧各一个点」擦出来的遮罩完全一样。
    """
    ipad = open_touch(browser, server.port)
    # getCoalescedEvents 造不出来，只能直接喂给输入层——回放走的也是这条路
    probe = """([coalesce]) => {
      __t.band({ count: 80, from: -260, step: 6 });
      // 一笔走了一段圆弧，六个采样点：落笔一个，之后五个在同一帧里
      const arc = [];
      for (let i = 0; i < 6; i++) {
        arc.push(__t.sample(300 + i * 9, 400 - Math.sin((i / 5) * Math.PI) * 8,
                            { altitudeAngle: 0.9, azimuthAngle: 0.8 }));
      }
      __t.feed('down', arc[0]);
      if (coalesce) {
        __t.feed('move', { ...arc[5], getCoalescedEvents: () => arc.slice(1) });
      } else {
        for (const sample of arc.slice(1)) __t.feed('move', sample);
      }
      __t.feed('up', arc[5]);
      return __t.mask();
    }"""
    one_frame = ipad.evaluate(probe, [True])
    per_frame = ipad.evaluate(probe, [False])
    assert one_frame, "应该留下遮罩"
    # 六个采样点都要落进遮罩里，不能只剩首尾
    assert sum((len(c) - 1) // 2 for c in one_frame) >= 6, one_frame
    assert one_frame == per_frame


def test_one_drag_stays_one_mask_chain(browser, server):
    """一次连续拖动只攒一条胶囊链，不是一个采样点一条。

    橡皮的粗细每个采样点都重新平滑一次，收敛是指数的，永远差那么一点点。
    判「还是同一次扫掠」原来用的是半径严格相等，于是几乎判不出来：一份真机
    录像里一次擦除攒出 113 条链、82 个互不相同的半径，而它们在两位小数上全是
    同一个值。链一多，裁剪开销（随段数平方涨）和同步的体量都跟着涨。
    """
    ipad = open_touch(browser, server.port)
    chains = ipad.evaluate("""() => {
      __t.band();
      // 倾角一路缓慢变化：平滑出来的半径每一下都不一样，正是真机的样子
      const samples = [];
      for (let k = 0; k < 120; k++) {
        samples.push(__t.sample(260 + k * 2, 400,
                                { altitudeAngle: 0.9 + k * 0.0008, azimuthAngle: 0.8 }));
      }
      __t.drive(samples);
      return { chains: __t.mask().length, segs: __t.maskSizes()[0] };
    }""")
    assert chains["segs"] >= 100, chains
    # 一次拖动、一条链。允许因为半径真的走远了而断开几次，但不能一下一条
    assert chains["chains"] <= 3, chains


def test_mask_is_thinned_before_it_is_baked_into_cuts(browser, server):
    """遮罩攒到上限先抽稀，抽不动了才落实成切分。

    落实成切分是看得见的变化：啃出来的形状换成平口断面，贴边的细条还会被一起
    清掉。以前一条笔画上擦够 400 个采样点就触发，iPad 上 120Hz 只要三秒多，
    在一大块墨上来回擦几下就撞上了，手感上就是「擦着擦着忽然多出一道平口」。

    裁剪的开销随段数是平方涨的（400 段整屏重画 2.9 ms、1000 段 15 ms、
    2000 段 57 ms），所以不能靠放宽上限解决，只能让段数真的变少。抽稀不改形状的
    那一半在 tests/js/eraser.test.mjs。
    """
    ipad = open_touch(browser, server.port)
    # 一千下——iPad 上 120Hz 差不多八秒连续擦一条笔画，还得是遮罩不是切分
    out = ipad.evaluate("""() => {
      __t.band();
      const samples = [];
      for (let k = 0; k < 1000; k++) {
        samples.push(__t.sample(300 + 140 * Math.sin(k / 18), 400 + 10 * Math.sin(k / 5),
          { altitudeAngle: 0.9 + 0.02 * Math.sin(k / 7), azimuthAngle: 0.8 }));
      }
      __t.drive(samples);
      return {
        strokes: __t.strokeCount(),
        segs: __t.maskSizes(),
        cut: __t.strokes().filter((s) => s.cut).length,
      };
    }""")
    assert out["cut"] == 0, out
    assert out["strokes"] == 1, out
    assert max(out["segs"]) <= 400, out


def test_erased_trace_is_continuous(browser, server):
    """橡皮扫过的地方不许有残留墨迹——沿路径逐点采样，一个点都不许剩。

    这一条抓的是「擦痕断成一排小块」那个 bug：遮罩原来用 even-odd 裁剪，而
    even-odd 算的是对称差不是并集，一次拖动里相邻两段胶囊在共用的圆端点处必然
    重叠，重叠处被算两次、判定成「不擦」，于是每隔一个采样点就留下一块正好等于
    橡皮直径的墨。

    以前所有用例和所有对照图用的都是**单独一段**胶囊，穿孔只在两段以上时出现，
    所以全绿也测不出来。这里必须是连续拖动。
    """
    ipad = open_touch(browser, server.port)
    pick_pixel_eraser(ipad)
    result = """([tilt]) => {
      // 一大片实心墨迹，像用马克笔来回涂出来的那样
      const strokes = [];
      for (let row = 0; row < 12; row++) {
        const p = [];
        for (let i = 0; i <= 24; i++) p.push(120 + i * 22, 160 + row * 16, 1);
        strokes.push({ id: 'f' + row, tool: 'marker', color: '#1b1b1f', w: 34, p, n: row });
      }
      __t.putStrokes(strokes);

      // 橡皮走一条带弯的路径，一路擦过去
      const path = [];
      for (let i = 0; i < 70; i++) {
        const t = i / 69;
        path.push([180 + t * 440, 200 + Math.sin(t * 5) * 70 + t * 40]);
      }
      __t.penAlong(path, tilt);

      // 把这一块单独渲染出来，逐点看橡皮中心还有没有墨
      const { inkAt } = __t.render();
      const left = path.slice(3, -3).filter(([x, y]) => inkAt(x, y) === true).length;
      return { 残留: left, 带遮罩: __t.strokes().filter((s) => s.m.length).length };
    }"""
    for radius in (5, 9, 16):
        got = ipad.evaluate(result, [TILT[radius]])
        assert got["带遮罩"] > 0, got
        assert got["残留"] == 0, (radius, got)


# ----------------------------------------------------------------- 遮罩与切分


def test_pixel_eraser_always_masks(browser, server):
    """像素橡皮只有一种处理方式：记遮罩，不拆笔画。

    曾经按「橡皮半径是否不小于笔画半宽」分成切断和啃两种走法。压感沿笔画变化、
    局部半宽跟着变，同一次拖动走到一半判定就会跨过阈值，前半截被切出平口断面、
    后半截变成啃，来回跳。原生也是只记遮罩。
    """
    ipad = open_touch(browser, server.port)
    pick_pixel_eraser(ipad)
    state = "() => __t.strokes().map((s) => [s.id, s.m.length])"
    # 笔半宽 15、橡皮半径 5：切不断，只能沿上沿啃一道 —— 笔画还是那一条，多了遮罩
    ipad.evaluate(ONE_LINE, ["wide", 30, 400])
    pen_along(ipad, [[80, -12], [320, -12]], 5)
    assert ipad.evaluate(state) == [["wide", 1]]

    # 从停下的地方接着啃，接成同一条链而不是两条
    pen_along(ipad, [[320, -12], [360, -12]], 5)
    [chain] = ipad.evaluate("() => __t.mask('wide')")
    assert sorted({round(x) for x in chain[1::2]}) == [80, 320, 360]

    # 橡皮和笔一样粗也还是遮罩，不会把笔画拆成两条——拆不拆由遮罩的形状决定，
    # 不是另一种模式。
    ipad.evaluate(ONE_LINE, ["wide", 10, 400])
    pen_along(ipad, [[80, 0], [320, 0]], 6)
    assert ipad.evaluate(state) == [["wide", 1]]


def test_mask_does_not_grow_without_bound(browser, server):
    """遮罩不能无限堆：裁剪开销和胶囊数成正比，来回涂同一块地方是堆积的主要来源。

    新胶囊整个盖住的旧胶囊直接丢掉；攒过上限就看看是不是已经啃断了，断了就
    落实成独立笔画、把用掉的胶囊丢掉。
    """
    ipad = open_touch(browser, server.port)
    pick_pixel_eraser(ipad)
    sizes = "() => __t.maskSizes()"
    ipad.evaluate(ONE_LINE, ["wide", 40, 600])
    pen_along(ipad, [[40, -16], [560, -16], [40, -16]], 6)
    assert max(ipad.evaluate(sizes)) <= 4
    # 涂五十个来回，胶囊数不该跟着涨五十倍
    ipad.evaluate(ONE_LINE, ["wide", 40, 600])
    pen_along(ipad, [[40, -16], [560, -16]] * 50 + [[40, -16]], 6)
    assert 0 < max(ipad.evaluate(sizes)) <= 8

    # 擦够 MASK_LIMIT 次不同的地方，遮罩落实成切分、清空
    dabs = """([passes, tilt]) => {
      for (let i = 0; i < passes; i++) {
        const x = 20 + i * 20;
        __t.penAlong([[x, -16], [x, 16]], tilt);  // 每次擦一个新地方
      }
    }"""
    ipad.evaluate(ONE_LINE, ["wide", 40, 12000])
    ipad.evaluate(dabs, [60, TILT[6]])
    assert ipad.evaluate(sizes) == [60]  # 没到上限，还是一条笔画挂着遮罩
    ipad.evaluate(ONE_LINE, ["wide", 40, 12000])
    ipad.evaluate(dabs, [500, TILT[6]])
    baked = ipad.evaluate(sizes)
    assert len(baked) > 1  # 过了上限，落实成了好几条
    assert max(baked) <= 400


def cut_then_touch_left(ipad):
    """一条从 0 到 400 的横线：像素橡皮在正中间横着擦一刀，把它断成两截，再换对象橡皮点左边那一截。
    返回擦完那一刀时板上的笔画 ``[(id, 有没有擦痕)]``。"""
    pick_pixel_eraser(ipad)
    ipad.evaluate(ONE_LINE, ["long", 6, 400])
    pen_along(ipad, [[200, -40], [200, 0], [200, 40]], 24)
    after_cut = ipad.evaluate("() => __t.strokes().map((s) => [s.id, s.m.length > 0])")
    pick_object_eraser(ipad)
    pen_along(ipad, [[60, 0], [60, 0]], 6)
    return after_cut


def spans(page):
    """每一笔从哪个 x 到哪个 x。"""
    return [(min(s["p"][0::3]), max(s["p"][0::3])) for s in page.evaluate("() => __t.strokes()")]


def test_object_eraser_deletes_only_the_piece_you_touch(browser, server):
    """像素橡皮把一笔断成两截之后，对象橡皮点哪一截只删哪一截。

    像素橡皮不拆笔画，只给笔画挂一条遮罩（见 docs/format.md）。所以看上去断成
    两截的笔画其实还是一条，两截共用一个 id——对象橡皮点任意一截都会把整条删掉。

    现在对象橡皮碰到带遮罩的笔画时先按缺口切成独立的几条，再只删碰到的那一条。
    """
    ipad = open_touch(browser, server.port)
    # 像素橡皮擦完仍然是一条（挂着遮罩），这是设计如此
    assert cut_then_touch_left(ipad) == [["long", True]]
    # 对象橡皮点左边：左边没了，右边还在
    left = spans(ipad)
    assert not [s for s in left if s[0] < 100], left
    assert [s for s in left if s[1] > 300], left


def test_undo_after_erasing_one_piece_brings_the_whole_stroke_back(browser, server):
    """点掉一截之后撤销，要把原来那一条整个换回来，不是只回来一截。

    对象橡皮删这一截之前先做了切分，撤销记录记的是「原来那一条换成这几截」加上
    「这一截被删了」两件事，合成一条：换回原来那一条，把切出来的段全部清掉。
    """
    ipad = open_touch(browser, server.port)
    cut_then_touch_left(ipad)
    ipad.click('button[aria-label="撤销"]')
    # 换回来的是完整的那一条，从 0 铺到 400
    [(start, end)] = spans(ipad)
    assert start <= 1 and end >= 399


# ----------------------------------------------------------------- 性能


def test_erase_keeps_up_on_a_crowded_board(browser, server):
    """擦除的开销只跟扫过的那一片有关，不跟白板上一共有多少笔有关。

    以前每个指针事件都要把整块白板过一遍（还顺带整个数组重排一次），笔一多就卡。
    现在按空间网格取候选，插入和删除也改成只动该动的那几条。
    """
    ipad = open_touch(browser, server.port)
    pick_pixel_eraser(ipad)
    bench = """([count, tilt]) => {
      const strokes = [];
      for (let i = 0; i < count; i++) {
        const p = [];
        const x0 = 100 + Math.floor(i / 40) * 26;
        const y0 = 100 + (i % 40) * 22;
        for (let j = 0; j < 14; j++) p.push(x0 + j * 1.8, y0 + j * 0.4, 0.6);
        strokes.push({ id: 'b' + i, tool: 'pen', color: '#1b1b1f', w: 3, p, n: i });
      }
      __t.putStrokes(strokes);
      const t0 = performance.now();
      // 每一步都抬一次笔，撤销记录、要发出去的操作都在里面
      for (let i = 0; i < 60; i++) __t.penAlong([[120 + i * 7, 300], [127 + i * 7, 300]], tilt);
      const took = performance.now() - t0;
      return [took, __t.strokes().filter((s) => s.m.length).length];
    }"""
    small, few = ipad.evaluate(bench, [400, TILT[25]])
    large, many = ipad.evaluate(bench, [4000, TILT[25]])
    assert few and many, "两次都要真的擦到"
    # 笔画数翻十倍，耗时不该跟着翻。留足余量，这是防回归不是跑分
    assert large < small * 4 + 20, (small, large)


def test_erase_only_repaints_what_it_touched(browser, server):
    """擦除不整屏重绘，只重画被动过的那一块——iPad 上卡就卡在这里。

    加笔画可以直接往底图上叠，删笔画不行：墨迹已经合成进去了，只能把那一块
    连背景一起重画。整屏重绘是「和白板上一共有多少笔成正比」，几千笔的板上
    每帧都要十几毫秒，而擦除每一帧都要重来一次。
    """
    mac, ipad = open_pages(browser, server.port)
    for row in range(5):
        draw(ipad, [(200 + i * 18, 250 + row * 60) for i in range(35)])
    wait_strokes(mac, 5)

    pick_pixel_eraser(ipad)
    ipad.bring_to_front()  # 后面那个页面不跑动画帧
    ipad.wait_for_function("() => __t.drawn()")
    result = ipad.evaluate(
        """async ([tilt]) => {
      const before = __t.fullRedraws();
      const init = { pointerId: 5, altitudeAngle: (tilt * Math.PI) / 180, azimuthAngle: 0.8 };
      const frame = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
      __t.fire('pointerdown', 500, 370, init);  // 中间那一条上
      for (let i = 1; i < 6; i++) {
        __t.fire('pointermove', 500 + i * 3, 370, init);
        await frame();                  // 每一步都画出来
      }
      __t.fire('pointerup', 515, 370, init);
      await frame();
      return { fulls: __t.fullRedraws() - before, strokes: __t.strokeCount(),
               masked: __t.strokes().filter((s) => s.m.length).length };
    }""",
        [TILT[12]],
    )
    assert result["fulls"] == 0  # 一次整屏重绘都没有
    assert result["strokes"] == 5  # 像素橡皮不拆笔画，只记遮罩
    assert result["masked"] > 0  # 确实擦到了


# ----------------------------------------------------------------- 同步


def test_erase_sends_one_batch_per_frame(browser, server):
    """一次拖动里的擦除操作攒起来每帧发一次，不是每个指针事件发一条。"""
    mac, ipad = open_pages(browser, server.port)
    draw(ipad, LINE)
    wait_strokes(mac, 1)

    # 重新载入，从连接的开头看起：之后发出去的每一条操作都记下来
    ops = []

    def sent(frame):
        message = json.loads(frame)
        if message["t"] == "op":
            ops.append(message["op"]["op"])

    ipad.on("websocket", lambda socket: socket.on("framesent", sent))
    reload(ipad)
    wait_strokes(ipad, 1)
    pick_pixel_eraser(ipad)
    ipad.bring_to_front()  # 两个页面里只有前面那个一直在跑动画帧
    ipad.evaluate(
        """async ([tilt]) => {
      const init = { pointerId: 5, altitudeAngle: (tilt * Math.PI) / 180, azimuthAngle: 0.8 };
      __t.fire('pointerdown', 400, 400, init);
      for (let i = 1; i < 12; i++) __t.fire('pointermove', 400 + i * 20, 400, init);  // 一帧之内连发 12 个事件
      await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));  // 到帧末才发出去
      __t.fire('pointerup', 620, 400, init);
    }""",
        [TILT[12]],
    )
    ipad.wait_for_function("() => __t.maskSizes()[0] > 0 && __t.allSent()")
    assert ops == ["mask"]  # 十二个事件合成一条遮罩操作


def test_a_long_erase_survives_the_round_trip(browser, server):
    """擦掉的东西不能在同步这一圈里丢掉。

    像素橡皮每擦一下就往遮罩里加一段胶囊，一次长擦除能攒出上百条链。服务端按
    MAX_MASK_CHAINS 截断，截完的结果既广播给对端，也顺着回执盖回发送端自己——
    于是这边刚擦掉的墨，过一会儿自己又回来了一部分，对端和存档里也少擦。真机
    录像里一次擦除攒到 113 条链，截到 64，丢掉 43%。

    判据是擦过的地方在两端都真的擦掉了，而不是链数对得上：链怎么攒是实现细节，
    擦过的地方该没墨才是用户看到的东西。
    """
    mac, ipad = open_pages(browser, server.port)
    draw(ipad, [(200 + i * 8, 400) for i in range(100)], pressure=0.9)
    wait_strokes(ipad, 1)
    wait_strokes(mac, 1)

    ink = """(spots) => {
      const { inkAt } = __t.render();
      return spots.filter(([x, y]) => inkAt(x, y)).length;
    }"""
    spots = ipad.evaluate("() => Array.from({ length: 80 }, (_, i) => __t.toBoard(221 + i * 9, 400))")
    assert ipad.evaluate(ink, spots) == mac.evaluate(ink, spots) == 80  # 擦之前这些地方都有墨

    # 沿着这条笔画一下一下地点着擦：每一下都是独立的一笔，各自成一条链
    pick_pixel_eraser(ipad)
    ipad.evaluate("""() => {
      const init = { pointerId: 5, altitudeAngle: 1.1, azimuthAngle: 0.8 };
      for (let i = 0; i < 80; i++) __t.stroke([[220 + i * 9, 400], [223 + i * 9, 400]], init);
    }""")
    # 回执都回来了（本机被盖回的话这时已经盖完），Mac 也收齐了全部广播
    ipad.wait_for_function("() => __t.allSent()")
    wait_seq(mac, ipad)
    here, there = ipad.evaluate(ink, spots), mac.evaluate(ink, spots)
    assert here == 0, f"本机上还有 {here} 处擦过的地方留着墨"
    assert there == 0, f"对端上还有 {there} 处擦过的地方留着墨"


def test_our_own_mask_echo_does_not_rewind_the_erase(browser, server):
    """自己发出去的遮罩从服务器回来时，不能盖掉本地已经擦到的新位置。

    遮罩发的是全量。回执回到手里时本地往往已经又擦了几下，照盖就是拿旧快照
    覆盖新状态：擦掉的点白丢，下一段胶囊也接不回去，链断开、断口处细成一道
    脖子——擦痕于是一节一节，像一串香肠。

    这一条只有走完整条网络路径才看得见：`recorder.replay` 是直接改本地状态的，
    服务器根本不认识那些笔画，mask 操作被丢弃、回执从不返回，所以回放永远是
    干净的。真机上回执是回来的。

    判据：一次连续拖动只攒一条链、一个点都不少，而且对端拿到的是同一份。
    """
    mac, ipad = open_pages(browser, server.port)
    draw(ipad, [(150 + i * 6, 400) for i in range(120)], pressure=0.9)
    wait_strokes(ipad, 1)
    wait_strokes(mac, 1)
    ipad.wait_for_function("() => __t.allSent()")
    pick_pixel_eraser(ipad)

    steps = 120
    # 回执慢一点回来，把真机上的局域网往返放大出来：故意注入的延迟，别的照旧走真的网络
    got = ipad.evaluate(
        """async ([steps]) => {
      __t.delayAcks(60);
      const init = { pointerId: 9, tiltX: 47, tiltY: 20 };
      __t.fire('pointerdown', 160, 400, init);
      for (let k = 1; k <= steps; k++) {
        __t.fire('pointermove', 160 + k * 5, 400, init);
        // 让出一帧：擦一下、发一次、回执插进来，正是真机的节奏
        await new Promise((r) => requestAnimationFrame(r));
      }
      __t.fire('pointerup', 160 + steps * 5, 400, init);
      // 等推迟的回执都回来
      const end = performance.now() + 5000;
      while (!__t.allSent() && performance.now() < end) {
        await new Promise((r) => requestAnimationFrame(r));
      }
      const m = __t.strokes()[0].m;
      return { chains: m.length, pts: m.reduce((a, c) => a + (c.length - 1) / 2, 0) };
    }""",
        [steps],
    )
    assert got["chains"] == 1, got
    assert got["pts"] == steps + 1, got

    # 对端还是要收得到：不回放自己的回执，不等于不发给别人
    wait_seq(mac, ipad)
    mark = "() => __t.strokes()[0].m"
    assert mac.evaluate(mark) == ipad.evaluate(mark), "对端的遮罩要和本机一致"
