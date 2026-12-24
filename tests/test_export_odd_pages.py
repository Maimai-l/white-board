"""页面边界写得不规范的 PDF：导出的笔迹和原件内容要和屏幕上在同一个地方（033 的 B2）。

屏幕上的页面由 pdfium 画，页面多大、看到哪一块都是它说了算；导出由 pypdf 写。两边对页面框的
读法不一样时，笔迹会丢在页面外面或者错位，而且不报错。

前半是黑盒：像用户一样导入 PDF、写字、导出，把导出的 PDF 渲染出来，和屏幕上要到的页面图
（``/api/doc/<id>/<页>``）比。后半拿随机写坏的页面逐个和 pdfium 对。
"""

import io
import random

import pytest

from tests.test_export import Image, connect, draw, export, line, make_client, pdf_images, pdfium, pypdf, run
from whiteboard import docworker, inkpdf

RED, GREEN, BLUE = "#ff0000", "#00c000", "#0000ff"
# 原件自己的内容：一块蓝色。下面每一种页面都看得见它
CONTENT = b"0 0 1 rg 120 120 60 40 re f"
MEDIA = b"/MediaBox[0 0 400 600]"


def stream(body):
    return b"<</Length %d>>\nstream\n%s\nendstream" % (len(body), body)


def raw_pdf(*pages, tree=b"", root=b"", more=(), content=CONTENT, common=b"/Resources<<>>/Contents 3 0 R"):
    """手写的 PDF。``pages`` 是每一页字典里的内容，``common`` 是每页都有的，``tree`` 写在 Pages 节点上（给各页
    继承），``root`` 写在目录里。``content`` 是 3 号内容流，``more`` 是另外的对象，从 100 号起。pypdf 写不出这些不规范的写法。"""
    kids = b" ".join(b"%d 0 R" % (10 + i) for i in range(len(pages)))
    objects = {
        1: b"<</Type/Catalog/Pages 2 0 R%s>>" % root,
        2: b"<</Type/Pages/Kids[%s]/Count %d%s>>" % (kids, len(pages), tree),
        3: stream(content),
    }
    for i, page in enumerate(pages):
        objects[10 + i] = b"<</Type/Page/Parent 2 0 R%s%s>>" % (common, page)
    for i, body in enumerate(more):
        objects[100 + i] = body
    return numbered(objects)


def numbered(objects):
    """``{编号: 内容}`` 写成一份 PDF，1 号是目录。"""
    out, offsets = b"%PDF-1.7\n", {}
    for number, body in objects.items():
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 1\n0000000000 65535 f \n"
    out += b"".join(b"%d 1\n%010d 00000 n \n" % item for item in offsets.items())
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (max(objects) + 1, start)


# 名字、PDF、屏幕上这一页多大。大小写死在这里：说明每一种写法屏幕上看到的是哪一块
ODD_PAGES = [
    # 规范的写法放在一起，免得修坏了
    ("plain", raw_pdf(MEDIA), (400, 600)),
    ("origin-not-zero", raw_pdf(b"/MediaBox[-100 50 300 650]"), (400, 600)),
    ("crop-inside", raw_pdf(MEDIA + b"/CropBox[20 30 300 500]"), (280, 470)),
    ("user-unit", raw_pdf(MEDIA + b"/UserUnit 2"), (400, 600)),
    ("inherited", raw_pdf(b"", tree=MEDIA + b"/CropBox[20 30 300 500]/Rotate 90"), (470, 280)),
    # 反着写
    ("media-reversed", raw_pdf(b"/MediaBox[400 600 0 0]"), (400, 600)),
    ("media-half-reversed", raw_pdf(b"/MediaBox[400 0 0 600]"), (400, 600)),
    ("media-reversed-origin", raw_pdf(b"/MediaBox[300 650 -100 50]"), (400, 600)),
    ("media-reversed-rotated", raw_pdf(b"/MediaBox[400 600 0 0]/Rotate 270"), (600, 400)),
    ("crop-reversed", raw_pdf(MEDIA + b"/CropBox[300 500 20 30]"), (280, 470)),
    ("inherited-reversed", raw_pdf(b"", tree=b"/MediaBox[400 600 0 0]/CropBox[300 500 20 30]"), (280, 470)),
    # CropBox 伸到 MediaBox 外面：看到的是重叠的那一块
    ("crop-bigger", raw_pdf(MEDIA + b"/CropBox[-50 -50 500 700]"), (400, 600)),
    ("crop-bigger-rotated", raw_pdf(MEDIA + b"/CropBox[-50 -50 500 700]/Rotate 90"), (600, 400)),
    ("crop-sticks-out", raw_pdf(MEDIA + b"/CropBox[100 100 500 700]"), (300, 500)),
    ("crop-sticks-out-rotated", raw_pdf(MEDIA + b"/CropBox[100 -10 500 300]/Rotate 180"), (300, 300)),
    # CropBox 用不了：看到的是整个 MediaBox
    ("crop-empty", raw_pdf(MEDIA + b"/CropBox[0 0 0 0]"), (400, 600)),
    ("crop-flat", raw_pdf(MEDIA + b"/CropBox[0 0 400 0]"), (400, 600)),
    ("crop-no-numbers", raw_pdf(MEDIA + b"/CropBox[]"), (400, 600)),
    ("crop-three-numbers", raw_pdf(MEDIA + b"/CropBox[0 0 200]"), (400, 600)),
    ("crop-five-numbers", raw_pdf(MEDIA + b"/CropBox[0 0 200 300 9]"), (400, 600)),
    ("crop-null", raw_pdf(MEDIA + b"/CropBox null"), (400, 600)),
    ("crop-not-an-array", raw_pdf(MEDIA + b"/CropBox 7"), (400, 600)),
    ("crop-strings", raw_pdf(MEDIA + b"/CropBox[(0) (0) (200) (300)]"), (400, 600)),
    ("crop-missing-object", raw_pdf(MEDIA + b"/CropBox 99 0 R"), (400, 600)),
    ("crop-numbers-by-reference", raw_pdf(MEDIA + b"/CropBox[0 0 100 0 R 9 0 R]", more=[b"200"]), (400, 600)),
    # MediaBox 用不了：当成 Letter
    ("media-missing", raw_pdf(b""), (612, 792)),
    ("media-empty", raw_pdf(b"/MediaBox[0 0 0 0]"), (612, 792)),
    ("media-three-numbers", raw_pdf(b"/MediaBox[0 0 400]"), (612, 792)),
    ("media-empty-under-inherited", raw_pdf(b"/MediaBox[0 0 0 0]", tree=MEDIA), (612, 792)),
    ("media-empty-with-crop", raw_pdf(b"/MediaBox[0 0 0 0]/CropBox[0 0 700 800]"), (612, 792)),
    # 按规范什么都看不到、或者大得没法放：显示整个 MediaBox，再不行就是 Letter
    ("crop-outside", raw_pdf(MEDIA + b"/CropBox[1000 1000 1200 1200]"), (400, 600)),
    ("crop-outside-rotated", raw_pdf(b"", tree=MEDIA + b"/CropBox[400 0 800 600]/Rotate 90"), (600, 400)),
    ("crop-overlaps-a-hair", raw_pdf(MEDIA + b"/CropBox[399.999 0 800 600]"), (400, 600)),
    ("crop-outside-letter", raw_pdf(b"/CropBox[1000 1000 1200 1200]"), (612, 792)),
    ("media-enormous", raw_pdf(b"/MediaBox[0 0 20000000 20000000]"), (612, 792)),
    ("media-missing-with-crop", raw_pdf(b"/CropBox[10 10 200 300]"), (190, 290)),
    # /Rotate 不是 90 的倍数、不是数
    ("rotate-negative", raw_pdf(MEDIA + b"/Rotate -90"), (600, 400)),
    ("rotate-100", raw_pdf(MEDIA + b"/Rotate 100"), (600, 400)),
    ("rotate-minus-100", raw_pdf(MEDIA + b"/Rotate -100"), (600, 400)),
    ("rotate-45", raw_pdf(MEDIA + b"/Rotate 45"), (400, 600)),
    ("rotate-string", raw_pdf(MEDIA + b"/Rotate (90)"), (400, 600)),
]


def page_ink(name, box):
    """一页上的两笔：红的是横线，绿的是竖线，都偏在左上角，翻转、旋转、平移都看得出来。"""
    x, y, w, h = box
    return [
        line(f"{name}-r", x + w * 0.2, y + h * 0.15, x + w * 0.6, y + h * 0.15, color=RED, width=8),
        line(f"{name}-g", x + w * 0.1, y + h * 0.25, x + w * 0.1, y + h * 0.45, color=GREEN, width=8),
    ]


def area_of(image, color, box=None):
    """某种颜色在图上的包围盒（像素），没有就是 None。"""
    from PIL import ImageChops

    want = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
    near = [c.point(lambda v, t=t: 255 if abs(v - t) < 90 else 0) for c, t in zip(image.convert("RGB").split(), want)]
    return ImageChops.multiply(ImageChops.multiply(near[0], near[1]), near[2]).getbbox()


def assert_same_place(got, want, what, slack=2):
    if want is None:
        assert got is None, f"{what}：屏幕上没有，导出在 {got}"
        return
    assert got is not None, f"{what}：导出里没有"
    assert all(abs(a - b) <= slack for a, b in zip(got, want)), f"{what}：导出在 {got}，屏幕上在 {want}"


def assert_page_matches_screen(exported, screen, name):
    """``exported`` 是导出那一页渲染的图，``screen`` 是屏幕上这一页的图，一样大小；笔迹是 :func:`page_ink`。"""
    assert exported.size == screen.size, name
    w, h = screen.size
    k = 8 / 2  # 马克笔半宽；图是一倍大小，1 像素 = 1 pt
    red = (w * 0.2 - k, h * 0.15 - k, w * 0.6 + k, h * 0.15 + k)
    green = (w * 0.1 - k, h * 0.25 - k, w * 0.1 + k, h * 0.45 + k)
    assert_same_place(area_of(exported, RED), red, f"{name} 的横线")
    assert_same_place(area_of(exported, GREEN), green, f"{name} 的竖线")
    assert_same_place(area_of(exported, BLUE), area_of(screen, BLUE), f"{name} 原件的蓝块")


async def import_pdf(client, data):
    response = await client.post("/api/doc?name=odd.pdf", data=data)
    assert response.status == 200, await response.text()
    return (await response.json())["board"]["id"]


async def page_boxes(client, board_id):
    pages = (await (await client.get(f"/api/export/{board_id}/pages")).json())["pages"]
    return [(p["x"], p["y"], p["w"], p["h"]) for p in pages]


async def screen_page(client, board_id, index, width):
    response = await client.get(f"/api/doc/{board_id}/{index}?w={round(width)}")
    assert response.status == 200, await response.text()
    return Image.open(io.BytesIO(await response.read())).convert("RGB")


@pytest.mark.parametrize("data, size", [case[1:] for case in ODD_PAGES], ids=[case[0] for case in ODD_PAGES])
def test_ink_lands_where_the_screen_shows_it(tmp_path, request, data, size):
    """导入、写两笔、导出 PDF：页面大小、两笔的位置、原件的内容都和屏幕上一样。"""
    name = request.node.callspec.id

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            (box,) = await page_boxes(client, board_id)
            await draw(ws, page_ink(name, box))
            pdf = await export(client, board_id, format="pdf")
            assert pdf.status == 200, await pdf.text()
            screen = await screen_page(client, board_id, 0, box[2])
            body = await pdf.read()
            await ws.close()
        return box, screen, body

    box, screen, body = run(main())
    assert box[2:] == size
    (exported,) = pdf_images(body)
    assert_page_matches_screen(exported, screen, name)


def test_a_document_of_odd_pages_keeps_every_page_right(tmp_path):
    """一份 PDF 里几页各有各的毛病，中间还插了一页空白页：整份导出和只导出其中一页，都和屏幕上一样。"""
    data = raw_pdf(
        b"/MediaBox[400 600 0 0]",
        b"/CropBox[-50 -50 500 700]",
        b"/CropBox[0 0 0 0]/Rotate 100",
        tree=MEDIA,
    )

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            inserted = await client.post(f"/api/board/{board_id}/pages", json={"action": "insert-after", "page": 0})
            assert inserted.status == 200, await inserted.text()
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            assert len(boxes) == 4
            originals = {0: 0, 2: 1, 3: 2}  # 白板第几页 → 原件第几页
            for index in originals:
                await draw(ws, page_ink(f"p{index}", boxes[index]))
            screens = {i: await screen_page(client, board_id, source, boxes[i][2]) for i, source in originals.items()}
            whole = await export(client, board_id, format="pdf")
            assert whole.status == 200, await whole.text()
            whole = await whole.read()
            one = await export(client, board_id, format="pdf", select=[3])
            assert one.status == 200, await one.text()
            one = await one.read()
            await ws.close()
        return screens, whole, one

    screens, whole, one = run(main())
    images = pdf_images(whole)
    assert len(images) == 4
    for index, screen in screens.items():
        assert_page_matches_screen(images[index], screen, f"第 {index + 1} 页")
    (image,) = pdf_images(one)
    assert_page_matches_screen(image, screens[3], "只导出第 4 页")


# pypdf 和 pdfium 读出来不一样的写法：写出去的那一页和屏幕上不是同一个样子
DAMAGED = {
    "size": raw_pdf(b"/MediaBox[0 0 400.5.5 600]"),
    "missing-object-over-inherited": raw_pdf(b"/CropBox 99 0 R", tree=MEDIA + b"/CropBox[20 30 300 500]"),
    "upside-down": raw_pdf(MEDIA + b"/Rotate 180.0.0"),  # 宽高一样，方向不同
    "upside-down-inherited": raw_pdf(b"/Rotate 99 0 R", tree=MEDIA + b"/Rotate 180"),
    "shifted": raw_pdf(b"/MediaBox[10.0.0 10 622.0.0 802]"),  # 宽高一样，原点不同
}


@pytest.mark.parametrize("name", DAMAGED)
def test_a_page_that_cannot_be_written_back_is_an_error_not_a_wrong_file(tmp_path, name):
    """写了字的页面写出去和屏幕上不一样：报错并说明是哪一页，不交出错位的文件。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, DAMAGED[name])
            ws, _ = await connect(client, board=board_id)
            (box,) = await page_boxes(client, board_id)
            await draw(ws, page_ink("x", box))
            pdf = await export(client, board_id, format="pdf")
            text = await pdf.text() if pdf.status != 200 else ""
            legacy = await client.get(f"/api/export/{board_id}")  # 不带 format 的旧地址
            png = await export(client, board_id, format="png", dpi=72)
            await ws.close()
            return pdf.status, text, legacy.status, png.status

    status, text, legacy, png = run(main())
    assert (status, legacy) == (400, 400)
    assert "第 1 页" in text
    assert png == 200  # 图片由 pdfium 直接画，照样导得出来


def test_a_file_that_cannot_be_written_back_says_so(tmp_path, caplog):
    """文件结尾的 startxref 没了：pdfium 修得好，屏幕上看得到；pypdf 读不了。说清楚导不出 PDF、能导出 PNG，不是笼统的「导出失败」。"""
    data = raw_pdf(MEDIA).rsplit(b"startxref", 1)[0]

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            (box,) = await page_boxes(client, board_id)
            await draw(ws, page_ink("x", box))
            pdf = await export(client, board_id, format="pdf")
            legacy = await client.get(f"/api/export/{board_id}")
            png = await export(client, board_id, format="png", dpi=72)
            await ws.close()
            return pdf.status, await pdf.text(), legacy.status, png.status

    status, text, legacy, png = run(main())
    assert (status, legacy, png) == (400, 400, 200)
    assert "损坏" in text and "PNG" in text
    assert "docs.export_pdf" in caplog.text


def test_a_damaged_page_only_stops_the_exports_it_would_spoil(tmp_path, caplog):
    """第 2 页写坏了。没在它上面写字，整份和只导出它都照常，日志写一行；写了字，没选中它的导出仍然照常。"""
    data = raw_pdf(MEDIA, b"/MediaBox[0 0 400.5.5 600]", MEDIA)

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            await draw(ws, page_ink("p0", boxes[0]))
            screen = await screen_page(client, board_id, 0, boxes[0][2])

            async def attempt(select):
                response = await export(client, board_id, format="pdf", select=select)
                return response.status, await response.read()

            clean = [await attempt(select) for select in (None, [0], [1])]
            logged = caplog.text
            await draw(ws, page_ink("p1", boxes[1]))
            inked = [await attempt(select) for select in (None, [0, 2], [1])]
            await ws.close()
        return screen, clean, logged, inked

    screen, clean, logged, inked = run(main())
    assert [status for status, _ in clean] == [200, 200, 200]
    assert [len(pdf_images(body)) for _, body in clean] == [3, 1, 1]
    assert "原件第 2 页" in logged
    assert [status for status, _ in inked] == [400, 200, 400]
    for _, body in (clean[0], clean[1], inked[1]):
        assert_page_matches_screen(pdf_images(body)[0], screen, "第 1 页")


def test_one_page_without_a_visible_area_does_not_stop_the_import(tmp_path, caplog):
    """第 2 页的 CropBox 整个在 MediaBox 外面（033 的 B8）：以前整份导不进来，只说文件读不出来。
    现在三页都在，第 2 页显示整页，页号和导出都对得上，日志写明是第几页。"""
    data = raw_pdf(MEDIA, b"/MediaBox[0 0 300 500]/CropBox[1000 1000 1200 1200]", MEDIA + b"/Rotate 90")

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            for index, box in enumerate(boxes):
                await draw(ws, page_ink(f"p{index}", box))
            screens = [await screen_page(client, board_id, i, box[2]) for i, box in enumerate(boxes)]
            bodies = []
            for body in (
                {"format": "pdf"},
                {"format": "pdf", "select": [1]},
                {"format": "png", "select": [1], "dpi": 72},
            ):
                response = await export(client, board_id, **body)
                assert response.status == 200, await response.text()
                bodies.append(await response.read())
            await ws.close()

            # 导入对话框那条路：先暂存，再只挑第 2、3 页
            staged = await (await client.post("/api/doc/stage?name=odd.pdf", data=data)).json()
            thumb = await client.get(f"/api/doc/stage/{staged['stage']}/1?w=300")
            assert thumb.status == 200
            made = await client.post(f"/api/doc/stage/{staged['stage']}", json={"pages": [1, 2]})
            assert made.status == 200, await made.text()
            picked = await page_boxes(client, (await made.json())["board"]["id"])
        return boxes, screens, bodies, staged["pages"], picked

    boxes, screens, (whole, one, png), staged, picked = run(main())
    sizes = [(400, 600), (300, 500), (600, 400)]
    assert [box[2:] for box in boxes] == sizes
    assert [tuple(page) for page in staged] == sizes
    assert [box[2:] for box in picked] == sizes[1:]
    assert all(area_of(screen, BLUE) for screen in screens)  # 写坏的那一页看得到内容，不是一张白纸
    for index, image in enumerate(pdf_images(whole)):
        assert_page_matches_screen(image, screens[index], f"第 {index + 1} 页")
    assert_page_matches_screen(pdf_images(one)[0], screens[1], "只导出第 2 页")
    assert_page_matches_screen(Image.open(io.BytesIO(png)).convert("RGB"), screens[1], "第 2 页的 PNG")
    assert "第 2 页的页面框写坏了" in caplog.text


def test_a_page_object_used_twice_keeps_the_ink_of_each_page(tmp_path):
    """原件里第 1、3 页是同一个页对象（重复的页省地方的写法）：各写各的，导出也各是各的。
    以前两页都是第 3 页的笔迹，第 1 页写的没了，不报错。"""
    kids = b"/Kids[10 0 R 11 0 R]/Count 2"
    data = raw_pdf(MEDIA + b"/StructParents 0", MEDIA)
    assert data.count(kids) == 1
    data = data.replace(kids, b"/Kids[10 0 R 11 0 R 10 0 R]/Count 3")

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            red, green = page_ink("first", boxes[0])[0], page_ink("last", boxes[2])[1]
            await draw(ws, [red, green])
            bodies = []
            for body in ({}, {"select": [0]}, {"select": [2]}):
                response = await export(client, board_id, format="pdf", **body)
                assert response.status == 200, await response.text()
                bodies.append(await response.read())
            await ws.close()
        return bodies

    images = [[(area_of(i, RED), area_of(i, GREEN), area_of(i, BLUE)) for i in pdf_images(b)] for b in run(main())]
    whole, only_first, only_last = images
    assert [(red is not None, green is not None) for red, green, _ in whole] == [
        (True, False),
        (False, False),
        (False, True),
    ]
    assert_same_place(whole[0][0], (76, 86, 244, 94), "第 1 页的横线")
    assert_same_place(whole[2][1], (36, 146, 44, 274), "第 3 页的竖线")
    assert whole[0][2] == whole[1][2] == whole[2][2] != None  # noqa: E711 - 原件的内容三页一样
    assert (only_first, only_last) == ([whole[0]], [whole[2]])


# ------------------------------------------------------------------ 和 pdfium 逐个对


def random_box(rng):
    numbers = [rng.choice([0, 0, -50, 20, 100.5, 300, 400, 612, 700]) for _ in range(rng.choice([4] * 12 + [0, 3, 5]))]
    odd = rng.random()
    if odd < 0.05:
        return rng.choice([b"null", b"7", b"/Name", b"(text)", b"[/a (b) 200 300]", b"[true 0 200 300]", b"101 0 R"])
    return b"[" + b" ".join(b"100 0 R" if rng.random() < 0.05 else b"%g" % n for n in numbers) + b"]"


def random_keys(rng, share):
    keys = b""
    for key in (b"/MediaBox ", b"/CropBox "):
        if rng.random() < share:
            keys += key + random_box(rng)
    if rng.random() < share:
        turn = [b"0", b"90", b"180", b"270", b"-90", b"450", b"100", b"-100", b"45", b"89.9", b"90.0", b"(90)", b"null"]
        keys += b"/Rotate " + rng.choice(turn)
    return keys


def pdfium_view(data):
    """屏幕上由 pdfium 显示的：显示多大；左上角、右下角在 PDF 坐标里是哪两个点。"""
    import pypdfium2.raw as raw

    pdf = pdfium.PdfDocument(data)
    try:
        page = docworker.open_page(pdf, 0)
        try:
            rect = raw.FS_RECTF()
            assert raw.FPDF_GetPageBoundingBox(page.raw, rect)
            turned = {
                0: (rect.left, rect.top, rect.right, rect.bottom),
                90: (rect.left, rect.bottom, rect.right, rect.top),
                180: (rect.right, rect.bottom, rect.left, rect.top),
                270: (rect.right, rect.top, rect.left, rect.bottom),
            }
            return page.get_size(), turned[page.get_rotation()]
        finally:
            page.close()
    finally:
        pdf.close()


def test_page_geometry_agrees_with_pdfium_on_random_pages():
    """随机写坏的页面框和 /Rotate：矩阵把显示的左上角、右下角送到 pdfium 说的那两个点。"""
    rng = random.Random(33)
    repaired = 0
    for number in range(600):
        data = raw_pdf(random_keys(rng, 0.7), tree=random_keys(rng, 0.4), more=[b"250", b"[10 20 300 400]"])
        (width, height), corners = pdfium_view(data)
        page = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(data))).pages[0]
        (a, b, c, d, e, f), *shown = inkpdf.page_geometry(page)
        assert shown == pytest.approx([width, height], abs=1e-3), (number, data)
        got = (e, f, a * width + c * height + e, b * width + d * height + f)
        assert got == pytest.approx(corners, abs=1e-3), (number, data)
        repaired += inkpdf.page_box(page)[1]
    assert 30 < repaired < 300  # 两种都碰到了：照规则看得见的，和什么都看不到、改成整页的
