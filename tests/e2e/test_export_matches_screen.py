"""导出和屏幕对得上（用户 2026-12-06 反馈「导出和输入对不上，尤其是 PDF 和 PNG」）。

像用户一样：把一张白图导入成文档板（图上 1 像素就是白板的 1 个单位，屏幕、PNG、PDF 可以逐像素对齐），
用鼠标拿马克笔写一笔来回交叉的乱线和一笔带急弯收尾的线，再从导出对话框下载 PNG 和 PDF，
拿下载到的文件和屏幕上画出来的墨迹逐像素比。

两处原来对不上：导出前先把笔画的点抽稀了，轮廓和屏幕上的不一样（收尾的弯短了一截）；
PNG 用的是 even-odd 填充，笔画自己叠住的地方（圆头、交叉处）破成白圈和白缝。
"""

from __future__ import annotations

import io

import pytest

from e2e.support import open_mac, wait_strokes
from e2e.test_documents import HAS_DOC
from e2e.test_export_dialog import EXPORT, download

Image = pytest.importorskip("PIL.Image")
pdfium = pytest.importorskip("pypdfium2")

SIZE = (900, 640)
ORIGIN = (240, 20)  # 图的左上角放在画布的这个位置，比例 1；左边让开 Mac 的属性面板，笔画才落在画布上

# 白板画布上 [x, y, w, h] 这一块每个像素的 R+G+B（画布上也画着白色的页面）
SCREEN_SUMS = """([x, y, w, h]) => {
  const canvas = document.getElementById('base');
  const d = canvas.getContext('2d').getImageData(x, y, w, h).data;
  const out = [];
  for (let i = 0; i < d.length; i += 4) out.push(d[i] + d[i + 1] + d[i + 2]);
  return out;
}"""


def import_image(mac, path):
    """白板库 → 新建白板 → 导入 PDF 或图片 → 选这张图。"""
    mac.click('button[aria-label="白板库"]')
    mac.click(".lib-new")
    with mac.expect_file_chooser() as chooser:
        mac.click('.lib-new-panel button:has-text("导入 PDF 或图片…")')
    chooser.value.set_files(str(path))
    mac.wait_for_function(HAS_DOC, timeout=15000)


def stroke(mac, points, steps=6):
    """鼠标按住依次走过这些点，每段再细分成 ``steps`` 步：和真手写一样点很密。"""
    mac.mouse.move(*points[0])
    mac.mouse.down()
    for point in points[1:]:
        mac.mouse.move(*point, steps=steps)
    mac.mouse.up()


def ink_mask(sums):
    """哪些像素是墨迹：底是白的，离白色比墨色的一半还远就算。``sums`` 是每个像素的 R+G+B。"""
    cut = (765 + min(sums)) / 2
    return [1 if v < cut else 0 for v in sums]


def sums_of(image):
    data = image.convert("RGB").tobytes()
    return [data[i] + data[i + 1] + data[i + 2] for i in range(0, len(data), 3)]


def mismatch(a, b):
    """两张墨迹图不一样的像素占墨迹总面积（并集）的比例。"""
    union = sum(1 for x, y in zip(a, b) if x or y)
    differ = sum(1 for x, y in zip(a, b) if x != y)
    return differ / max(1, union)


@pytest.fixture
def written(browser, server, tmp_path):
    path = tmp_path / "白纸.png"
    Image.new("RGB", SIZE, (255, 255, 255)).save(path)
    mac = open_mac(browser, server.port)
    import_image(mac, path)
    mac.evaluate(
        f"() => {{ const v = whiteboard.viewport; v.scale = 1; v.x = {ORIGIN[0]}; v.y = {ORIGIN[1]};"
        " whiteboard.renderer.requestFull(); }"
    )
    mac.click('#toolbar button[aria-label="马克笔"]')
    top = mac.evaluate("() => whiteboard.input.stage.getBoundingClientRect().top")
    at = lambda x, y: (ORIGIN[0] + x, top + ORIGIN[1] + y)  # noqa: E731 - 图上坐标 → 屏幕坐标
    # 来回交叉的乱线：笔画自己叠住好几次
    stroke(mac, [at(x, y) for x, y in [(80, 120), (300, 160), (90, 180), (320, 110), (120, 220), (340, 200)]])
    # 一笔长横线，末尾一个急弯往回勾
    stroke(mac, [at(x, y) for x, y in [(80, 400), (560, 410), (600, 380), (585, 370)]], steps=10)
    # 一个圈：起笔和收笔的圆头叠在线上
    stroke(mac, [at(x, y) for x, y in [(650, 200), (760, 160), (800, 260), (700, 320), (640, 240), (690, 190)]])
    wait_strokes(mac, 3)
    screen = ink_mask(mac.evaluate(SCREEN_SUMS, [ORIGIN[0], ORIGIN[1], SIZE[0], SIZE[1]]))
    assert sum(screen) > 5000
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    return mac, screen


def test_the_png_export_draws_the_ink_where_the_screen_does(written):
    mac, screen = written
    mac.click('.export-seg button:has-text("PNG")')
    _name, body = download(mac, "导出 PNG")
    image = Image.open(io.BytesIO(body))
    # 对话框按所选的清晰度导出（图上 1 像素 = 1 pt），缩回图的原尺寸再比
    assert image.width / image.height == pytest.approx(SIZE[0] / SIZE[1], rel=0.01)
    image = image.convert("RGB").resize(SIZE, Image.BOX)
    assert mismatch(ink_mask(sums_of(image)), screen) < 0.04


def test_the_pdf_export_draws_the_ink_where_the_screen_does(written):
    mac, screen = written
    _name, body = download(mac, "导出 PDF")
    pdf = pdfium.PdfDocument(body)
    try:
        page = pdf[0]
        bitmap = page.render(scale=1)
        image = bitmap.to_pil().copy()
        bitmap.close()
        page.close()
    finally:
        pdf.close()
    assert image.size == SIZE
    assert mismatch(ink_mask(sums_of(image)), screen) < 0.04
