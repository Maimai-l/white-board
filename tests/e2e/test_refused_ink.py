"""Mac 不收、再发也不会收的内容（docs/backlog/033-silent-data-loss.md 的 A17）：要说一声，不能悄悄消失。"""

from __future__ import annotations

from e2e.support import draw, open_pages, wait_strokes

LINE = [(400, 300), (480, 360), (560, 320), (640, 420)]


def test_ink_the_mac_refuses_for_good_is_reported(browser, server, monkeypatch):
    mac, ipad = open_pages(browser, server.port)
    draw(ipad, LINE)
    wait_strokes(mac, 1)

    apply = type(server.hub.core.runtime(server.hub.current_id)).apply
    monkeypatch.setattr(
        type(server.hub.core.runtime(server.hub.current_id)),
        "apply",
        lambda self, op, *args, **kw: (None, "invalid") if op.get("op") == "add" else apply(self, op, *args, **kw),
    )
    draw(ipad, [(x, y + 120) for x, y in LINE])
    ipad.locator(".notice", has_text="部分内容无法保存").wait_for(timeout=5000)
    assert ipad.locator(".notice").count() == 1

    monkeypatch.undo()
    draw(ipad, [(x, y + 240) for x, y in LINE])
    wait_strokes(mac, 2)
