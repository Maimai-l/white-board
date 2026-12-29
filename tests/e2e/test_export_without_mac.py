"""iPad 不连 Mac 时导出（docs/backlog/041）：分页、画什么由网页算，App 只管画。

用自己的白板库时，``/api/export/…`` 回 501。这里让服务端也这样回，替 App 照网页给的清单画（own_export.py）；
真的 App 画出来什么样，在模拟器里检查（tools/ipad_offline/）。
"""

from __future__ import annotations

import io
import zipfile

import pypdf
import pytest

from e2e import own_export
from e2e.support import open_mac
from e2e.test_export_dialog import EXPORT, board_with_groups, dark_pixels, download, open_dialog, pdf_pages
from e2e.test_export_matches_screen import import_image

Image = pytest.importorskip("PIL.Image")


def without_mac(page, answer=None):
    """返回收到的每一份清单。"""
    asked = []

    def drawn(route):
        asked.append(route.request.post_data_buffer)
        if answer:
            return route.fulfill(status=answer, body="")
        kind, body = own_export.draw(asked[-1], None, None, None)
        return route.fulfill(status=200, content_type=kind, body=body)

    page.route("**/api/export/**", lambda route: route.fulfill(status=501, body=""))
    page.route("**/api/export/*/drawn", drawn)
    return asked


def test_a_board_exports_as_a_pdf_with_its_pages(browser, server):
    mac = board_with_groups(browser, server, [(150, 200), (1000, 600)])
    without_mac(mac)
    open_dialog(mac, 2)
    name, body = download(mac, "导出 PDF")
    assert name.endswith(".pdf")
    assert pdf_pages(body) == 2
    assert dark_pixels(body) > 20
    mac.wait_for_selector(".export-dialog", state="detached")


def test_pages_export_as_pictures_in_one_file(browser, server):
    mac = board_with_groups(browser, server, [(150, 200), (1000, 600)])
    asked = without_mac(mac)
    open_dialog(mac, 2)
    mac.click('.export-seg button:has-text("PNG")')
    name, body = download(mac, "导出 PNG")
    assert name.endswith(".zip")
    assert len(asked) == 2  # 一次画一页，几十页也不会一起放在内存里
    with zipfile.ZipFile(io.BytesIO(body)) as packed:
        assert packed.testzip() is None
        names = packed.namelist()
        assert [one[-7:] for one in names] == ["-01.png", "-02.png"]
        for one in names:
            with Image.open(io.BytesIO(packed.read(one))) as image:
                assert image.convert("L").point(lambda v: 255 if v < 100 else 0).getbbox(), one


def test_a_document_that_is_not_downloaded_says_what_to_do(browser, server, tmp_path):
    path = tmp_path / "卷子.png"
    Image.new("RGB", (400, 300), "white").save(path)
    mac = open_mac(browser, server.port)
    import_image(mac, path)
    without_mac(mac, answer=404)
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    mac.click('.export-footer button:has-text("导出 PDF")')
    mac.wait_for_selector('.notice:has-text("连接 Mac 后可导出")')
    assert mac.locator(".export-dialog").is_visible()
