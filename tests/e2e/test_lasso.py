"""套索（docs/backlog/017-lasso.md）。

现在这里测的是套索底下那一层：换掉笔画（update）、加入、删除，两台设备同步、一步撤销。
界面（圈、拖、拉角、菜单）等设计稿确认后再做，那时这里补上像用户一样操作的测试。
这几个测试直接调用白板的接口，是接口层的测试，不是黑盒测试。
"""

from __future__ import annotations

from e2e.support import draw, open_pages, wait_strokes

FIRST_X = "() => whiteboard.state.strokes.length ? whiteboard.state.strokes[0].p[0] : null"


def moved(page, dx):
    return page.evaluate(
        """(dx) => whiteboard.state.strokes.map((s) => ({ ...s, p: s.p.map((v, i) => (i % 3 === 0 ? v + dx : v)) }))""",
        dx,
    )


def test_moving_strokes_syncs_and_undoes_in_one_step(browser, server):
    mac, ipad = open_pages(browser, server.port)
    draw(mac, [(300, 300), (360, 330), (420, 300)], pointer_type="mouse")
    wait_strokes(ipad, 1)
    start = ipad.evaluate(FIRST_X)
    mac.evaluate("(strokes) => whiteboard.updateStrokes(strokes)", moved(mac, 100))
    ipad.wait_for_function(f"(want) => Math.abs(({FIRST_X})() - want) < 0.01", arg=start + 100)
    mac.evaluate("() => whiteboard.undo()")
    ipad.wait_for_function(f"(want) => Math.abs(({FIRST_X})() - want) < 0.01", arg=start)
    mac.evaluate("() => whiteboard.redo()")
    ipad.wait_for_function(f"(want) => Math.abs(({FIRST_X})() - want) < 0.01", arg=start + 100)
    assert ipad.evaluate("() => whiteboard.state.strokes.length") == 1


def test_copied_strokes_and_deleted_strokes_sync(browser, server):
    mac, ipad = open_pages(browser, server.port)
    draw(mac, [(300, 300), (360, 330), (420, 300)], pointer_type="mouse")
    wait_strokes(ipad, 1)
    copy = mac.evaluate("() => whiteboard.state.strokes.map((s) => ({ ...s, id: s.id + '-copy' }))")
    mac.evaluate("(strokes) => whiteboard.insertStrokes(strokes)", copy)
    wait_strokes(ipad, 2)
    mac.evaluate("() => whiteboard.deleteStrokes(whiteboard.state.strokes.map((s) => s.id))")
    wait_strokes(ipad, 0)
    mac.evaluate("() => whiteboard.undo()")
    wait_strokes(ipad, 2)
