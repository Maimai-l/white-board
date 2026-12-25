"""画布的形状：大白板无限延伸；笔记宽度固定一页、只往下长，上下翻有惯性。"""

from __future__ import annotations

import pytest

from e2e.more import more_pick
from e2e.support import app_constant, draw, new_board, open_pages, stroke_count, touch_frames, wait_strokes

# 带时间间隔的一串触摸移动：快速划过有惯性，慢慢拖没有
FLICK = """
async ([points, pointerType, delay]) => {
  const init = { pointerType, pointerId: 77 };
  __t.fire('pointerdown', points[0][0], points[0][1], init);
  for (const [x, y] of points.slice(1)) {
    await new Promise((resolve) => setTimeout(resolve, delay || 8));
    __t.fire('pointermove', x, y, init);
  }
  const [x, y] = points[points.length - 1];
  __t.fire('pointerup', x, y, init);
}
"""

# 纸的左右两边、窗口的宽度
PAPER_EDGES = "() => [...__t.paperEdges(), innerWidth]"

# 等页面画完 n 帧：惯性滑动每帧走一步，不动了就是滑完了
FRAMES = """
(n) => new Promise((done) => {
  const next = () => (n-- > 0 ? requestAnimationFrame(next) : done());
  next();
})
"""

# 一帧一帧地看，等视口的 y 连着 n 帧不变（惯性滑动已经停了：滑行时每帧至少走零点几个
# 像素），返回是否等到了。最多等 timeout 毫秒
SETTLE_Y = """
async ([n, timeout]) => {
  const end = performance.now() + timeout;
  let last = __t.view()[1];
  let still = 0;
  while (still < n) {
    if (performance.now() > end) return false;
    await new Promise((done) => requestAnimationFrame(done));
    const y = __t.view()[1];
    still = y === last ? still + 1 : 0;
    last = y;
  }
  return true;
}
"""

SCALE = "() => __t.scale()"
ZOOM = "(scale) => __t.lookAt(500, 400, scale)"


def wheel(page, dx, dy, times=1):
    """转滚轮（或者触控板两指滑），等页面收到为止。"""
    page.evaluate("""() => {
      const seen = { count: 0 };
      window.wheels = seen;
      addEventListener('wheel', () => { seen.count += 1; }, { passive: true });
    }""")
    for _ in range(times):
        page.mouse.wheel(dx, dy)
    page.wait_for_function("(n) => window.wheels.count >= n", arg=times)


def zoom_all_the_way(page, direction):
    """按住 Ctrl 转滚轮（触控板捏合发的也是它），转到早就该到头了，返回停在多少倍。"""
    page.keyboard.down("Control")
    wheel(page, 0, direction * 100, times=40)
    page.keyboard.up("Control")
    return page.evaluate(SCALE)


def note_on_both(mac, ipad):
    """Mac 上新建一块笔记，等 iPad 也切过去、视图停稳。"""
    board = new_board(mac, "笔记")
    ipad.wait_for_function(
        "(id) => __t.board().id === id && __t.board().kind === 'note' && __t.viewStill()",
        arg=board,
    )


def test_canvas_is_infinite(browser, server):
    """画布没有边界：任意位置都能写，缩放只受上下限约束。"""
    mac, ipad = open_pages(browser, server.port)
    # 移到离原点很远的地方照样能画
    ipad.evaluate("() => __t.lookAt(50000, -30000, 1)")
    draw(ipad, [(300, 300), (400, 360), (500, 300)])
    wait_strokes(mac, 1)
    far = ipad.evaluate("() => __t.strokes()[0].p[0]")
    assert far > 40000, "远处的笔迹应该照常落在世界坐标上"

    # 视口不会被拉回任何边界
    x, y = ipad.evaluate("() => __t.view()")
    ipad.mouse.move(600, 400)
    wheel(ipad, 4000, -2500)
    ipad.evaluate(FRAMES, 10)  # 画过几帧，要拉回边界的话这时已经拉回去了
    assert ipad.evaluate("() => __t.view()") == [x - 4000, y + 2500]

    # 缩放仍然有上下限
    viewport = "packages/inksync/inksync/web/viewport.js"
    assert zoom_all_the_way(ipad, -1) == app_constant(viewport, "MAX_SCALE")
    assert zoom_all_the_way(ipad, 1) == app_constant(viewport, "MIN_SCALE")

    # 「回到内容」把笔迹带回视野
    visible = "() => { const [x, y] = __t.strokeStart(); return x > 0 && y > 0 && x < innerWidth && y < innerHeight; }"
    ipad.evaluate("() => __t.lookAt(0, 0, 1)")
    assert not ipad.evaluate(visible)
    more_pick(ipad, "回到内容")
    ipad.wait_for_function(visible)


def test_note_boards_only_extend_downwards(browser, server):
    """笔记：宽度固定成一页，纸外不落笔、也划不出去；大白板不受这些约束。"""
    mac, ipad = open_pages(browser, server.port)
    new_board(mac, "笔记")
    ipad.wait_for_function("() => __t.board().kind === 'note'")
    assert ipad.evaluate("() => __t.board().width") == 1000

    # 纸内照常书写
    ipad.evaluate("() => __t.lookAt(500, 400, 0.5)")
    x, y = ipad.evaluate("() => __t.toWindow(500, 400)")
    draw(ipad, [(x - 60, y), (x, y + 30), (x + 60, y)])
    wait_strokes(mac, 1)

    # 纸外不落笔，而是拖动画布
    before = ipad.evaluate("() => __t.view()")
    draw(ipad, [(40, 560), (50, 440), (60, 320)], pointer_id=9)  # 往上拖 = 向下翻页
    assert stroke_count(ipad) == 1, "纸外不应该留下笔迹"
    assert ipad.evaluate("() => __t.view()")[1] != before[1], "纸外拖动应该滚动页面"

    # 横向划不出纸外：纸比视口窄时始终居中
    ipad.mouse.move(600, 400)
    wheel(ipad, -3000, 0)
    left, right, width = ipad.evaluate(PAPER_EDGES)
    assert left > 0 and right < width

    # 页首之上翻不过去
    wheel(ipad, 0, -5000)
    assert ipad.evaluate("() => __t.toWindow(0, 0)[1] <= innerHeight * 0.1 + 1")


def test_flick_keeps_scrolling_with_momentum(browser, server):
    """笔记上下翻要有惯性：松手之后还会继续滑一段再停。"""
    mac, ipad = open_pages(browser, server.port)
    note_on_both(mac, ipad)
    y = "() => __t.view()[1]"

    points = [[590, 700 - i * 40] for i in range(9)]  # 快速上划
    # 松手那一刻的位置和松手之后的几帧放在同一次调用里量：分开量的话，
    # 机器一忙，量到「松手时」的位置时惯性可能已经滑完了
    released, glided = ipad.evaluate(
        f"async (args) => {{ await ({FLICK})(args); const at = __t.view()[1];"
        f" await ({FRAMES})(10); return [at, __t.view()[1]]; }}",
        [points, "touch", 8],
    )
    assert glided < released - 5, "松手之后应该继续往下滑"

    # 惯性按帧衰减，机器忙时帧少、滑得久：等它连着几帧不动，而不是等一段固定的时间
    assert ipad.evaluate(SETTLE_Y, [5, 10000]), "最后要停下来"
    settled = ipad.evaluate(y)
    ipad.evaluate(FRAMES, 10)
    assert abs(ipad.evaluate(y) - settled) < 0.5, "最后要停下来"

    # 慢慢拖不该有惯性：松手之后的十帧里视图一动不动
    slow = [[590, 600 - i * 4] for i in range(6)]
    before, after = ipad.evaluate(
        f"async (args) => {{ await ({FLICK})(args); const at = __t.view()[1];"
        f" await ({FRAMES})(10); return [at, __t.view()[1]]; }}",
        [slow, "touch", 30],
    )
    assert abs(after - before) < 0.5


# 页面正忙的时候手指在动：每一下的时间是手指真正动的时刻（相隔 gap 毫秒），空下来以后一起交给页面
LATE = """
([points, gap]) => {
  const stage = document.elementFromPoint(...points[0]);
  const began = performance.now() - gap * points.length;
  const send = (type, i, [clientX, clientY]) => {
    const event = new PointerEvent(type, {
      clientX, clientY, pointerType: 'touch', pointerId: 78, isPrimary: true, bubbles: true, cancelable: true,
      buttons: type === 'pointerup' ? 0 : 1, pressure: type === 'pointerup' ? 0 : 0.5,
    });
    Object.defineProperty(event, 'timeStamp', { value: began + gap * i });
    stage.dispatchEvent(event);
  };
  send('pointerdown', 0, points[0]);
  points.slice(1).forEach((at, i) => send('pointermove', i + 1, at));
  send('pointerup', points.length, points[points.length - 1]);
}
"""


@pytest.mark.webkit
def test_a_slow_drag_handled_late_does_not_glide(browser, server):
    """慢慢拖的时候页面正忙，几下移动攒到一起才处理：松手后不滑。同样攒着处理的，手指真的划得快还是要滑。"""
    mac, ipad = open_pages(browser, server.port)
    note_on_both(mac, ipad)
    y = "() => __t.view()[1]"
    move = f"async (args) => {{ ({LATE})(args); const at = __t.view()[1]; await ({FRAMES})(10); return [at, __t.view()[1]]; }}"
    start = ipad.evaluate(y)
    released, after = ipad.evaluate(move, [[[590, 600 - i * 8] for i in range(8)], 60])
    assert released < start - 40, "没有跟着手指走"
    assert abs(after - released) < 0.5, "慢慢拖不该滑出去"
    released, after = ipad.evaluate(move, [[[590, 600 - i * 30] for i in range(8)], 16])
    assert after < released - 5, "划得快的还是要接着滑"


def test_note_snaps_to_screen_width_when_close(browser, server):
    """缩放到接近一页宽时，松手自动吸附到屏幕两边。"""
    mac, ipad = open_pages(browser, server.port)
    note_on_both(mac, ipad)
    target = ipad.evaluate("() => innerWidth / 1000")
    tap = [[[590, 500], [590, 495]], "touch", 30]

    # 差一点点：松手后吸附
    ipad.evaluate(ZOOM, target * 1.045)
    ipad.evaluate(FLICK, tap)
    ipad.wait_for_function(
        "(t) => __t.viewStill() && Math.abs(__t.scale() - t) < t * 0.001",
        arg=target,
        timeout=3000,
    )
    left, right, width = ipad.evaluate(PAPER_EDGES)
    assert abs(left) < 0.5 and abs(right - width) < 0.5, "纸的左右边要贴住屏幕"

    # 差得远：不要自作主张
    ipad.evaluate(ZOOM, target * 1.6)
    ipad.evaluate(FLICK, tap)
    # 要吸附的话松手当下就开始了（见上面那一下）：等十帧，看缩放有没有被动过
    ipad.evaluate(FRAMES, 10)
    assert ipad.evaluate(SCALE) > target * 1.5


def lose_a_finger(ipad):
    """iPadOS 偶尔会把一根手指的指针捕获从 #stage 拿走（菜单、弹层在手指底下出现时），这根手指
    抬起时 pointerup 就落到别处，#stage 收不到。Chromium 不会这样，这里用脚本把捕获拿走、再把
    手指挪到工具栏上抬起，造出同样的局面——这是测试专用的接缝，只用来造出这个起点。"""
    box = ipad.locator("#pk-host .pk-picker").bounding_box()
    target = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def release():
        ipad.wait_for_function("() => __t.fingersDown() === 1")
        ipad.evaluate("() => __t.dropCapture()")

    touch_frames(ipad, [[(600, 400)], [(600, 420)], [target]], on_start=release)


def test_a_finger_lost_by_the_browser_does_not_turn_later_gestures_into_zoom(browser, server):
    """用户反馈（紧急）：iPad 上双指张开变成缩小，单指往下滑也变成缩小。

    一根手指的抬起没送到 #stage，手势里就一直记着这根「幽灵手指」：之后单指一拖，算成和它
    捏合，往下拖成了缩小；双指张开也拿它当其中一根。新的一次触摸开始（第一根手指落下）或
    所有手指都抬起时，还记着的触摸都是幽灵，要清掉。"""
    _mac, ipad = open_pages(browser, server.port, picker=True)
    ipad.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    lose_a_finger(ipad)

    before = ipad.evaluate(SCALE)
    touch_frames(ipad, [[(600, 300 + d)] for d in range(0, 200, 10)])  # 单指往下拖
    assert ipad.evaluate(SCALE) == before  # 只是平移，不缩放

    touch_frames(ipad, [[(500 - d, 400), (700 + d, 400)] for d in range(0, 150, 10)])  # 双指张开
    assert ipad.evaluate(SCALE) > before * 1.5  # 放大
