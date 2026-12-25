"""文档板（beta）：读原件、排版、归页与导出。"""

import io
import json
import math
import pathlib
import re
import subprocess

import pytest

from tests.node_here import node_path
from tests.pdf_here import pdf_here
from whiteboard import docs, inkpdf, models
from whiteboard.store import BoardStore

pypdf = pytest.importorskip("pypdf")
pytest.importorskip("pypdfium2")
Image = pytest.importorskip("PIL.Image")


def make_pdf(path, sizes=((595, 842), (595, 842), (400, 600)), rotations=None):
    writer = pypdf.PdfWriter()
    for index, (width, height) in enumerate(sizes):
        page = writer.add_blank_page(width=width, height=height)
        if rotations:
            page.rotation = rotations[index]
    with open(path, "wb") as handle:
        writer.write(handle)
    return path


def make_image(path, size=(800, 600), color=(240, 240, 240)):
    Image.new("RGB", size, color).save(path)
    return path


def stroke(points, tool="pen", color="#1b1b1f", width=3.0, stroke_id="s1"):
    flat = []
    for x, y in points:
        flat += [float(x), float(y), 0.7]
    return {"id": stroke_id, "tool": tool, "color": color, "w": width, "p": flat}


def wave(x0, y0, count=60, span=300, stroke_id="s"):
    return stroke(
        [(x0 + i * span / count, y0 + math.sin(i / 5) * 12) for i in range(count)],
        stroke_id=stroke_id,
    )


# ------------------------------------------------------------------ 读与排版


def test_probe_pdf(tmp_path):
    info = docs.probe(make_pdf(tmp_path / "a.pdf"))
    assert info["type"] == "pdf"
    assert [[round(w), round(h)] for w, h in info["pages"]] == [[595, 842], [595, 842], [400, 600]]


def test_probe_says_which_pages_it_repaired(tmp_path):
    """按页面框什么都看不到的页改成显示整页，并说出是哪几页；没有这样的页时不提。"""
    from pypdf.generic import RectangleObject

    path = make_pdf(tmp_path / "a.pdf")
    assert "repaired" not in docs.probe(path)
    writer = pypdf.PdfWriter(clone_from=str(path))
    writer.pages[1].cropbox = RectangleObject((1000, 1000, 1200, 1200))
    writer.write(path)
    info = docs.probe(path)
    assert info["repaired"] == [1]
    assert info["pages"][1] == [595.0, 842.0]


def test_probe_image(tmp_path):
    info = docs.probe(make_image(tmp_path / "a.png"))
    assert info["type"] == "image"
    assert info["pages"] == [[800.0, 600.0]]
    assert info["ext"] == ".png"


def test_probe_rejects_other_types(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("nope")
    with pytest.raises(docs.DocError):
        docs.probe(path)


def test_layout_centers_and_gaps():
    boxes = docs.layout([[600, 800], [400, 500]])
    assert boxes[0] == {"x": 0.0, "y": 0.0, "w": 600.0, "h": 800.0}
    assert boxes[1]["x"] == 100.0
    assert boxes[1]["y"] == 800.0 + docs.PAGE_GAP


def test_bounds_covers_all_pages():
    meta = {"doc": {"type": "pdf", "pages": [[600, 800], [400, 500]]}}
    assert docs.bounds(meta) == {
        "x0": 0.0,
        "x1": 600.0,
        "y0": 0.0,
        "y1": 800.0 + docs.PAGE_GAP + 500.0,
    }


def test_group_by_page_uses_nearest_page():
    boxes = docs.layout([[600, 800], [600, 800]])
    on_first = wave(50, 100, stroke_id="a")
    on_second = wave(50, boxes[1]["y"] + 100, stroke_id="b")
    in_gap = wave(50, boxes[0]["h"] + docs.PAGE_GAP / 2, stroke_id="c")
    groups = docs.group_by_page([on_first, on_second, in_gap], boxes)
    assert [s["id"] for s in groups[0]] == ["a", "c"]
    assert [s["id"] for s in groups[1]] == ["b"]


# ------------------------------------------------------------------ 几何编码


def test_simplify_drops_redundant_points():
    line = [(x, 0.0, 0.5) for x in range(100)]
    assert len(inkpdf.simplify(line, 0.35)) == 2


def test_simplify_keeps_shape():
    curve = [(x, math.sin(x / 4) * 20, 0.5) for x in range(100)]
    kept = inkpdf.simplify(curve, 0.35)
    assert 10 < len(kept) < len(curve)
    assert kept[0] == curve[0] and kept[-1] == curve[-1]


def test_outline_is_closed_band():
    points = [(0.0, 0.0, 1.0), (10.0, 0.0, 1.0), (20.0, 0.0, 1.0)]
    poly = inkpdf.flatten(inkpdf.outline_path(points, "pen", 4.0))
    assert len(poly) >= 2 * len(points)
    ys = [y for _, y in poly]
    assert max(ys) > 0 > min(ys)  # 两侧都有


def test_every_stroke_is_one_filled_outline():
    """不透明的笔也走填充轮廓：分段描边会在线宽变化处露出一串圆饼。"""
    stroke = {
        "id": "p",
        "tool": "pen",
        "color": "#1b1b1f",
        "w": 9.0,
        "p": [20, 20, 0.2, 40, 30, 0.9, 60, 20, 0.35, 80, 32, 0.8],
    }
    raw, _ = inkpdf.content_stream([stroke])
    assert raw.count(b"h f\n") == 1  # 整笔只填一次
    assert b" S\n" not in raw and b" w\n" not in raw  # 没有描边、没有线宽
    assert b" c\n" in raw  # 两侧是曲线，不是折线


@pytest.mark.parametrize(
    "rotation, point, expected",
    [
        (0, (10, 20), (10, 822)),  # 左上角 → PDF 左上
        (90, (10, 20), (20, 10)),
        (180, (10, 20), (585, 20)),
        (270, (10, 20), (575, 832)),
    ],
)
def test_page_matrix_maps_display_corner(rotation, point, expected):
    box = pypdf.generic.RectangleObject([0, 0, 595, 842])
    matrix, _, _ = inkpdf.page_matrix(rotation, box)
    a, b, c, d, e, f = matrix
    x, y = point
    assert (round(a * x + c * y + e), round(b * x + d * y + f)) == expected


def test_page_matrix_reports_rotated_size():
    box = pypdf.generic.RectangleObject([0, 0, 595, 842])
    _, width, height = inkpdf.page_matrix(90, box)
    assert (round(width), round(height)) == (842, 595)


def test_content_stream_is_integer_coordinates():
    raw, alphas = inkpdf.content_stream([wave(20, 20)])
    assert alphas == {"WBn100"}
    assert raw.startswith(b"q ") and raw.endswith(b"Q\n")
    points = [line for line in raw.split(b"\n") if line.endswith((b" m", b" l"))]
    assert points
    for line in points:  # 坐标经 cm 缩放后一律是整数，压缩率才上得去
        assert all(part.lstrip(b"-").isdigit() for part in line.split()[:2])


def test_highlighter_is_filled_once_per_pass():
    """往一个方向画只填一次，自己和自己重叠的地方不变深；折回来再填一次，两层叠着的地方变深。"""
    line = [v for i in range(20) for v in (20 + i * 8, 40, 0.5)]
    back = [v for i in range(20) for v in (172 - i * 8, 46, 0.5)]
    stroke = {"id": "h", "tool": "highlighter", "color": "#fed031", "w": 30}
    for points, fills in ((line, 1), (line + back, 2)):
        raw, states = inkpdf.content_stream([stroke | {"p": points}])
        assert states == {"WBd80"}
        assert raw.count(b"f\n") == fills
        assert b"S\n" not in raw


def test_the_highlighter_leaves_dark_ink_dark():
    """荧光笔盖过的黑字还是黑的，白底变成笔的颜色；深色纸上反过来，白字还是白的。"""
    Image = pytest.importorskip("PIL.Image")
    from whiteboard import inkraster

    mark = {"id": "h", "tool": "highlighter", "color": "#fed031", "w": 30}
    mark["p"] = [v for i in range(20) for v in (10 + i * 4, 30, 0.5)]
    for dark, paper, ink in ((False, "white", "black"), (True, "black", "white")):
        canvas = Image.new("RGBA", (100, 60), paper)
        canvas.paste(Image.new("RGBA", (10, 60), ink), (45, 0))
        inkraster.paint_strokes(canvas, [mark], dark=dark)
        assert canvas.getpixel((50, 30))[:3] == Image.new("RGB", (1, 1), ink).getpixel((0, 0))
        assert canvas.getpixel((25, 30))[:3] == pytest.approx((203, 166, 39) if dark else (254, 217, 90), abs=3)


def test_dark_highlighter_colours_are_lighter():
    """深颜色的荧光笔更淡，不然字和涂的颜色分不开。和 stroke.js 的 inkAlpha 对照。"""
    node = node_path()
    if node is None:
        pytest.skip("没有 node")
    colors = ["#000000", "#1b1b1f", "#0000ff", "#147efb", "#fc3142", "#53d769", "#fed031", "#ffffff"]
    script = """const { inkAlpha } = await import(process.argv[1]);
    const one = (color) => inkAlpha({ tool: "highlighter", color });
    process.stdout.write(JSON.stringify(process.argv.slice(2).map(one)));"""
    src = pathlib.Path(__file__).resolve().parents[1] / "packages/inksync/inksync/web/stroke.js"
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, src.as_uri(), *colors], capture_output=True, text=True, check=True
    )
    ours = [inkpdf.ink_alpha("highlighter", color) for color in colors]
    assert ours == json.loads(done.stdout)
    assert ours[0] == 0.3 and ours[-2] == 0.8 and ours == sorted(ours)


# -------------------------------------------------------------------- 导出


def test_export_pdf_keeps_pages_and_adds_ink(tmp_path):
    src = make_pdf(tmp_path / "src.pdf")
    out = tmp_path / "out.pdf"
    boxes = docs.layout(docs.probe(src)["pages"])
    strokes = [wave(60, box["y"] + 100, stroke_id="p%d" % i) for i, box in enumerate(boxes)]
    docs.export_pdf(src, strokes, out)

    reader = pypdf.PdfReader(out)
    assert len(reader.pages) == 3
    for page in reader.pages:
        blob = b"".join(part.get_object().get_data() for part in page[pypdf.generic.NameObject("/Contents")])
        assert b" l\n" in blob or b" m\n" in blob
        assert "/WBn100" in page["/Resources"]["/ExtGState"]


def test_export_pdf_without_strokes_does_not_grow(tmp_path):
    src = make_pdf(tmp_path / "src.pdf")
    out = tmp_path / "out.pdf"
    docs.export_pdf(src, [], out)
    assert out.stat().st_size <= src.stat().st_size + 1024
    assert len(pypdf.PdfReader(out).pages) == 3


def test_export_pdf_stays_small(tmp_path):
    """体积不能增加太多：一笔平均不超过 1400 字节。

    这里的 wave 是 300pt 长、来回拐了十来次的一笔，比真写字要费。

    这个数原来是 450（真机上用马克笔连写 800 笔约每笔 370 字节）。笔画的画法从
    「两侧各一条斜接偏移线接成一条闭合回路」换成「逐段求并」之后涨到 733：并集
    是一段一段画的，每段都要两条切线加一个圆帽，而原来一个采样点两侧各一条
    贝塞尔就够。换来的是导出的 PDF 里不会再出现白色缺口——旧画法在采样比笔粗密
    的时候内侧偏移点会折回去自交，nonzero 下自交出来的小环算 0，笔画里就破个洞。
    正确性比体积重要，所以预算按实测放到 800。

    后来去掉了导出前的抽稀（用户 2026-12-06 反馈导出和屏幕对不上）：轮廓是按采样点一路
    平滑出来的，抽掉点整条线就往弯的内侧收、收尾的急弯短一截，最多差出三十个单位。用全部
    采样点之后导出和屏幕逐点一致，这里实测从 733 涨到约 1250，预算放到 1400。用户那块真
    白板（106 笔马克笔）每笔约 970 字节。
    """
    src = make_pdf(tmp_path / "src.pdf")
    out = tmp_path / "out.pdf"
    boxes = docs.layout(docs.probe(src)["pages"])
    strokes = []
    for index in range(150):
        box = boxes[index % len(boxes)]
        strokes.append(wave(40, box["y"] + 40 + (index // 3) * 5, stroke_id="s%d" % index))
    docs.export_pdf(src, strokes, out)
    grew = out.stat().st_size - src.stat().st_size
    assert grew / len(strokes) < 1400


def test_export_image_draws_ink(tmp_path):
    src = make_image(tmp_path / "a.png", (400, 300), (255, 255, 255))
    out = tmp_path / "out.png"
    docs.export_image(src, [wave(50, 150, span=200, stroke_id="i")], out)
    with Image.open(out) as image:
        assert image.size == (400, 300)
        assert min(image.convert("L").tobytes()) < 128  # 真的画上去了


def test_export_image_without_strokes_matches_source(tmp_path):
    src = make_image(tmp_path / "a.png", (120, 90), (200, 210, 220))
    out = tmp_path / "out.png"
    docs.export_image(src, [], out)
    with Image.open(src) as a, Image.open(out) as b:
        assert a.convert("RGB").tobytes() == b.convert("RGB").tobytes()


def _line(x0, x1, y, width=10.0, **extra):
    stroke = {
        "id": "l",
        "tool": "marker",
        "color": "#000000",
        "w": width,
        "p": [x0, y, 0.5, (x0 + x1) / 2, y, 0.5, x1, y, 0.5],
    }
    stroke.update(extra)
    return stroke


def test_export_image_leaves_erased_areas_empty(tmp_path):
    src = make_image(tmp_path / "a.png", (400, 300), (255, 255, 255))
    out = tmp_path / "out.png"
    docs.export_image(src, [_line(50, 350, 150, m=[[20.0, 150.0, 150.0, 250.0, 150.0]])], out)
    with Image.open(out) as image:
        gray = image.convert("L")
        assert gray.getpixel((100, 150)) < 64  # 没擦的部分还在
        assert gray.getpixel((300, 150)) < 64
        for x in (140, 200, 260):
            assert gray.getpixel((x, 150)) > 250  # 擦过的部分导出后是空的


def test_export_image_keeps_cut_ends_flat(tmp_path):
    src = make_image(tmp_path / "a.png", (400, 300), (255, 255, 255))
    round_out, cut_out = tmp_path / "round.png", tmp_path / "cut.png"
    docs.export_image(src, [_line(50, 350, 150, width=20.0)], round_out)
    docs.export_image(src, [_line(50, 350, 150, width=20.0, cut=3)], cut_out)
    with Image.open(round_out) as a, Image.open(cut_out) as b:
        # 平口的笔画在两端没有圆头，导出结果必须和圆头的不同
        assert a.convert("L").tobytes() != b.convert("L").tobytes()


def test_export_dispatches_by_type(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", sizes=((300, 400),))
    png = make_image(tmp_path / "a.png", (100, 100))
    assert docs.export(pdf, [], tmp_path / "o.pdf").exists()
    assert docs.export(png, [], tmp_path / "o.png").exists()


def test_default_export_name():
    meta = {"doc": {"type": "pdf", "name": "讲义.pdf", "ext": ".pdf", "pages": [[1, 1]]}}
    assert docs.default_export_name(meta) == "讲义-批注.pdf"


# -------------------------------------------------------------------- 渲染


def test_render_pdf_page(tmp_path):
    src = make_pdf(tmp_path / "a.pdf")
    body, content_type = docs.render_page(src, 0, 400)
    assert content_type == "image/jpeg"
    with Image.open(io.BytesIO(body)) as image:
        assert abs(image.width - 400) <= 1  # pdfium 会把宽度向上取整


def test_render_image_page(tmp_path):
    src = make_image(tmp_path / "a.png", (800, 400))
    body, content_type = docs.render_page(src, 0, 300)
    with Image.open(io.BytesIO(body)) as image:
        assert image.size == (300, 150)


def test_render_clamps_width(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", sizes=((595, 842),))
    body, _ = docs.render_page(src, 0, 99999)
    with Image.open(io.BytesIO(body)) as image:
        assert image.width == docs.MAX_RENDER_WIDTH


def test_render_rejects_bad_index(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", sizes=((595, 842),))
    with pytest.raises(docs.DocError):
        docs.render_page(src, 5, 400)


def test_a_page_drawn_once_is_kept_for_the_next_device(tmp_path, monkeypatch):
    """两台设备看同一页：第二台要同一张图时不再画一遍；原件换了、宽度不同时照样重新画。"""
    drawn = []
    real = docs.render_page
    monkeypatch.setattr(docs, "render_page", lambda *args: drawn.append(args[1:]) or real(*args))
    monkeypatch.setattr(docs, "_page_cache", docs.OrderedDict())
    src = make_pdf(tmp_path / "a.pdf")
    first = docs.cached_page(src, 0, 400)
    assert docs.cached_page(src, 0, 400) == first
    assert drawn == [(0, 400)]
    docs.cached_page(src, 0, 640)
    make_pdf(src, sizes=((300, 300), (300, 300)))
    assert docs.cached_page(src, 0, 400) != first
    assert drawn == [(0, 400), (0, 640), (0, 400)]


def test_kept_pages_stay_under_the_limit_and_the_oldest_goes_first(tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "a.pdf")
    monkeypatch.setattr(docs, "_page_cache", docs.OrderedDict())
    monkeypatch.setattr(docs, "render_page", lambda path, index, width: (b"x" * 40, "image/jpeg"))
    monkeypatch.setattr(docs, "PAGE_CACHE_BYTES", 100)
    for width in (200, 300, 200, 400):  # 200 又用了一次，最久没用的是 300
        docs.cached_page(src, 0, width)
    assert [key[-1] for key in docs._page_cache] == [200, 400]


# -------------------------------------------------------------- 模型与存储


def v1(meta):
    """1.0.x 文件里的元数据读进来之后的样子：核心的转换，加上白板应用的钩子。"""
    return models.sanitize_meta(models.convert_v1_meta(models.sanitize_meta({"id": "d1", **meta})))


def test_meta_keeps_doc_info():
    meta = v1({"kind": "doc", "doc": {"type": "pdf", "name": "a.pdf", "ext": ".pdf", "pages": [[595, 842]]}})
    assert models.kind_of(meta) == "doc"
    assert models.doc_of(meta)["pages"] == [[595.0, 842.0]]
    assert meta["canvas"] == {"mode": "fixed", "width": 595.0, "height": 842.0}
    assert meta["layers"] == [
        {"src": "/api/doc/d1/0?w={w}", "x": 0.0, "y": 0.0, "width": 595.0, "height": 842.0, "sheet": True}
    ]


def test_meta_without_doc_falls_back_to_board():
    assert models.kind_of(v1({"kind": "doc"})) == "board"
    assert models.kind_of(v1({"kind": "doc", "doc": {"type": "pdf", "pages": []}})) == "board"


def test_meta_drops_doc_on_plain_board():
    meta = v1({"kind": "board", "doc": {"type": "pdf", "pages": [[1, 1]]}})
    assert models.doc_of(meta) is None and models.kind_of(meta) == "board"


def test_store_import_and_delete(tmp_path):
    store = BoardStore(tmp_path / "data")
    data = make_pdf(tmp_path / "a.pdf").read_bytes()
    meta = store.import_doc(data, "讲义.pdf")
    assert models.kind_of(meta) == "doc" and meta["name"] == "讲义"
    path = store.doc_path(meta["id"])
    assert path is not None and path.read_bytes() == data
    assert models.doc_of(store.load_board(meta["id"])[0])["pages"]

    store.delete_board(meta["id"])
    assert store.doc_path(meta["id"]) is None


def test_store_rejects_unsupported_file(tmp_path):
    store = BoardStore(tmp_path / "data")
    with pytest.raises(docs.DocError):
        store.import_doc(b"hello", "notes.txt")
    assert not list(store.docs_dir.iterdir())


def test_store_cleans_up_broken_file(tmp_path):
    store = BoardStore(tmp_path / "data")
    with pytest.raises(docs.DocError):
        store.import_doc(b"not really a pdf", "broken.pdf")
    assert not list(store.docs_dir.iterdir())


def test_page_geometry_reads_inherited_rotate():
    """/Rotate 与页面框写在 Pages 节点上时也要认，否则笔迹会落到旋转前的坐标上。"""
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject

    parent = DictionaryObject()
    parent[NameObject("/Rotate")] = NumberObject(90)
    parent[NameObject("/MediaBox")] = ArrayObject([NumberObject(v) for v in (0, 0, 595, 842)])
    page = DictionaryObject()
    page[NameObject("/Parent")] = parent

    assert inkpdf.inherited(page, "/Rotate") == 90
    matrix, width, height = inkpdf.page_geometry(page)
    assert (round(width), round(height)) == (842, 595)
    assert matrix == [0.0, 1.0, 1.0, 0.0, 0.0, 0.0]


def test_page_geometry_falls_back_to_letter():
    from pypdf.generic import DictionaryObject

    _, width, height = inkpdf.page_geometry(DictionaryObject())
    assert (round(width), round(height)) == (612, 792)


def test_export_matches_rendered_orientation(tmp_path):
    """导出的坐标系必须和渲染出来的页面一致（各个 /Rotate 都要对得上）。"""
    import pypdfium2 as pdfium

    src = make_pdf(
        tmp_path / "a.pdf",
        sizes=((595, 842), (595, 842), (595, 842), (595, 842)),
        rotations=(0, 90, 180, 270),
    )
    boxes = docs.layout(docs.probe(src)["pages"])
    strokes = []
    for index, box in enumerate(boxes):
        # 每页左上角画一小段，渲染出来应该也在左上角
        points = [(box["x"] + 20 + i * 4, box["y"] + 20) for i in range(20)]
        strokes.append(stroke(points, width=8.0, stroke_id="r%d" % index))
    out = tmp_path / "out.pdf"
    docs.export_pdf(src, strokes, out)

    pdf = pdfium.PdfDocument(str(out))
    try:
        for index in range(4):
            page = pdf[index]
            image = page.render(scale=0.5).to_pil().convert("L")
            width, height = image.size
            corner = image.crop((0, 0, width // 3, height // 4))
            rest = image.crop((width // 2, height // 2, width, height))
            assert min(corner.tobytes()) < 100, f"第 {index} 页左上角没有笔迹"
            assert min(rest.tobytes()) > 200, f"第 {index} 页笔迹跑到别处去了"
    finally:
        pdf.close()


def bloat_with_revisions(path, rounds=4, payload_kb=120):
    """手工追加几次「增量保存」：每次新写一个内容流，旧的留在文件里没人引用。

    iPad 上反复批注保存就是这个形状——批注没多，文件却一版版堆上去。
    """
    for _ in range(rounds):
        data = path.read_bytes()
        reader = pypdf.PdfReader(str(path))
        page = reader.pages[0]
        num = reader.trailer["/Root"]["/Pages"]["/Kids"][0].idnum
        new_num = max(max(v.keys()) for v in reader.xref.values() if v) + 1
        blob = ("q " + ("0 0 m 1 1 l S " * (payload_kb * 1024 // 14)) + "Q").encode()
        out = bytearray(data)
        if not out.endswith(b"\n"):
            out += b"\n"
        offsets = {new_num: len(out)}
        out += f"{new_num} 0 obj\n<< /Length {len(blob)} >>\nstream\n".encode()
        out += blob + b"\nendstream\nendobj\n"
        offsets[num] = len(out)
        out += f"{num} 0 obj\n<< /Type /Page /Parent {page.raw_get('/Parent').idnum} 0 R".encode()
        out += f" /MediaBox [0 0 595 842] /Contents {new_num} 0 R /Resources << >> >>\nendobj\n".encode()
        start = len(out)
        prev_at = data.rfind(b"startxref")
        prev_off = int(data[prev_at + 9 :].split()[0])
        out += b"xref\n"
        for obj, off in sorted(offsets.items()):
            out += f"{obj} 1\n{off:010d} 00000 n \n".encode()
        root = reader.trailer.raw_get("/Root").idnum
        out += f"trailer\n<< /Size {new_num + 1} /Root {root} 0 R /Prev {prev_off} >>".encode()
        out += f"\nstartxref\n{start}\n%%EOF\n".encode()
        path.write_bytes(bytes(out))
    return path


def test_export_drops_the_originals_dead_revisions(tmp_path):
    """原件里堆了多少次增量保存，导出时都会被甩掉——只留还被引用的那一版。

    PDF 允许把改动追加在文件末尾、旧版本原样留着，反复保存就会一版版堆起来。
    导出走的是「把可达的对象重新写一遍」，没人引用的自然不会跟过来。
    """
    src = bloat_with_revisions(make_pdf(tmp_path / "src.pdf", sizes=((595, 842),)))
    assert src.read_bytes().count(b"%%EOF") == 5  # 原件里有五版
    assert src.stat().st_size > 400 * 1024

    out = tmp_path / "out.pdf"
    docs.export_pdf(src, [wave(60, 200, stroke_id="s1")], out)
    assert out.read_bytes().count(b"%%EOF") == 1  # 导出的是干干净净一版
    # 四版里只有最后一版还被引用，那一版理应留着，前三版的内容流全掉了
    assert out.stat().st_size < src.stat().st_size / 3


def test_repeated_exports_do_not_grow(tmp_path):
    """同一块白板导出多少次都一样大：原件只读，笔迹另存，每次都是从头写一遍。"""
    src = make_pdf(tmp_path / "src.pdf", sizes=((595, 842),))
    strokes = [wave(60, 120 + i * 9, stroke_id="s%d" % i) for i in range(20)]
    sizes = []
    for _ in range(5):
        out = tmp_path / "out.pdf"
        docs.export_pdf(src, strokes, out)
        sizes.append(out.stat().st_size)
    assert len(set(sizes)) == 1, sizes


def test_thin_ink_in_the_pdf_has_smooth_edges(tmp_path):
    """细笔写的字导出成 PDF，放大看边缘是光滑的，不是一节一节的台阶。

    坐标取整到 1/4 pt 时，1.5 宽的线一处粗一处细，差两成。
    """
    import pypdfium2 as pdfium

    arc = stroke([(40 + i * 3, 200 + 30 * math.sin(i / 25)) for i in range(120)], width=1.5)
    out = tmp_path / "out.pdf"
    docs.export_pdf(make_pdf(tmp_path / "src.pdf", sizes=((595, 842),)), [arc], out)
    scale = 16
    page = pdfium.PdfDocument(str(out))[0].render(scale=scale, crop=(60, 580, 200, 160)).to_pil().convert("L")
    widths = []
    for x in range(0, page.width, 7):
        column = page.crop((x, 0, x + 1, page.height)).tobytes()
        slope = 30 / 75 * math.cos((60 + x / scale - 40) / 75)  # 竖着量的，按这里的斜度折成垂直于线的粗细
        widths.append(sum(255 - v for v in column) / (255 - 27) / scale / math.hypot(1, slope))
    assert len(widths) > 500
    assert max(widths) - min(widths) < 0.12, (min(widths), max(widths))


def test_the_pressure_curve_is_the_same_on_both_sides():
    """屏幕和导出必须用同一条压感曲线，常数抄错一个导出就和屏幕不一样粗。

    直接从 stroke.js 里读常数比对，别靠人去记两边改没改。
    """
    src = (pathlib.Path(__file__).resolve().parents[1] / "packages/inksync/inksync/web/stroke.js").read_text(
        encoding="utf-8"
    )

    def constant(name):
        m = re.search(rf"^const {name} = (-?[\d.]+);", src, re.M)
        assert m, name
        return float(m.group(1))

    assert constant("PEN_KNEE") == inkpdf.PEN_KNEE
    assert constant("PEN_FLOOR") == inkpdf.PEN_FLOOR
    assert constant("PEN_GAMMA") == inkpdf.PEN_GAMMA
    names = (
        "PEN_LEAST PEN_GAIN PEN_MOST SPARSE_GAP START_NOISE MAX_NUDGE MIN_SPACING NIB_THICKNESS NIB_CORNER BEND VEER "
    )
    names += "MOST_STEPS START_TAPER END_TAPER START_TIP END_TIP TAPER_STEP TAP SHORT DOT "
    names += "TIP_SPARSE SPARSE_LOOSE SPARSE_NUDGE SPARSE_CORNER HOOK MOST_HOOK HOOK_TURN SPARSE_STEPS"
    for name in names.split():
        assert constant(name) == getattr(inkpdf, name), name
    # 平滑用的两张权重表
    for name in ("PLACE", "WEIGHT"):
        table = re.search(rf"^const {name} = (\[.*?^\]);", src, re.M | re.S)
        assert table, name
        rows = json.loads(re.sub(r",\s*\]", "]", table.group(1)))
        assert [(tuple(weights), total) for weights, total in rows] == list(getattr(inkpdf, name)), name
    # 以前写的笔画用的曲线，两个端点：压感为 0 剩 PEN_FLOOR，用满力正好是设定的线宽
    assert inkpdf.radius("pen", 2.0, 0.0) == pytest.approx(inkpdf.PEN_FLOOR)
    assert inkpdf.radius("pen", 2.0, 1.0) == pytest.approx(1.0)
    # 新写的：压感为 0 剩 PEN_LEAST，最粗 PEN_MOST
    assert inkpdf.radius("pen", 2.0, 0.0, inkpdf.PEN_TIP) == pytest.approx(inkpdf.PEN_LEAST)
    assert inkpdf.radius("pen", 2.0, 1.0, inkpdf.PEN_TIP) == pytest.approx(inkpdf.PEN_MOST)


def test_cut_ends_are_flat_in_the_pdf_too(tmp_path):
    """切口在屏幕上是平口，导出也得是平口，不然导出一次缺口又被圆头填回去。

    判据是墨迹往端点外伸出去多少：圆头多伸出大约一个半径，平口一点都不伸。
    不数指令条数，也不卡到小数点后几位——圆帽是分段画的，外加轮廓那层二次贝塞尔
    穿的是中点，会把圆帽往里收一点点。画法一换，卡死的数字就会假红。
    """
    points = [(0.0, 0.0, 1.0), (40.0, 0.0, 1.0), (80.0, 0.0, 1.0)]
    half = inkpdf.radius("pen", 16.0, 1.0)

    def span(cut):
        xs = [c[-2] for c in inkpdf.outline_path(points, "pen", 16.0, cut)]
        return min(xs), max(xs)

    def round_end(value, at):
        """圆头：伸出去的量在一个半径的 ±10% 之内。"""
        assert 0.9 * half <= abs(value - at) <= 1.1 * half, (value, at, half)

    def flat_end(value, at):
        """平口：一点都不伸出去（留 0.05 pt 给浮点）。"""
        assert abs(value - at) <= 0.05, (value, at)

    round_end(span(0)[0], 0.0)
    round_end(span(0)[1], 80.0)
    flat_end(span(1)[0], 0.0)
    round_end(span(1)[1], 80.0)
    round_end(span(2)[0], 0.0)
    flat_end(span(2)[1], 80.0)
    flat_end(span(3)[0], 0.0)
    flat_end(span(3)[1], 80.0)


def test_export_honours_cut_ends(tmp_path):
    """导出时 cut 要真的传下去，不是只有 outline_path 支持。"""
    plain = dict(stroke([(0, 0), (40, 0), (80, 0)], width=16.0))
    cut = dict(plain, cut=3)
    body_plain, _ = inkpdf.content_stream([plain], (0.0, 0.0))
    body_cut, _ = inkpdf.content_stream([cut], (0.0, 0.0))
    assert body_plain != body_cut


def test_erased_trace_has_no_leftover_ink(tmp_path):
    """橡皮扫过的地方不许有残留墨迹——沿路径采样，一个点都不许剩。

    这一条抓的是「擦痕断成一排小块」那个 bug：裁剪路径原来把一次拖动的所有胶囊
    塞进同一条 even-odd 路径，而相邻两段在共用的圆端点处必然重叠，重叠处被算了
    两次、判定成「不裁」，于是每隔一段就留下一块正好等于橡皮直径的墨。

    以前所有用例用的都是单独一段胶囊，穿孔只在两段以上时出现，所以测不出来。
    """
    import pypdfium2 as pdfium

    radius = 6.0
    # 一条很粗的横笔，橡皮沿着它中间横着划过去（多段，相邻段必然重叠）
    ink = stroke([(40 + i * 10, 200) for i in range(40)], width=60.0)
    path = [(60.0 + i * 7, 200.0) for i in range(50)]
    chain = [radius] + [v for point in path for v in point]
    bitten = dict(ink, m=[chain])

    src = make_pdf(tmp_path / "a.pdf", sizes=((595, 842),))
    out = tmp_path / "out.pdf"
    box = docs.layout(docs.probe(src)["pages"])[0]
    shifted = dict(
        bitten,
        p=[v + (box["x"] if i % 3 == 0 else box["y"] if i % 3 == 1 else 0) for i, v in enumerate(bitten["p"])],
        m=[[chain[0]] + [v + (box["x"] if i % 2 == 0 else box["y"]) for i, v in enumerate(chain[1:])]],
    )
    docs.export_pdf(src, [shifted], out)

    scale = 2.0
    pdf = pdfium.PdfDocument(str(out))
    try:
        image = pdf[0].render(scale=scale).to_pil().convert("L")
    finally:
        pdf.close()

    # 沿橡皮中心线采样：每个点周围半个橡皮半径内都该是白的
    dark = []
    for px, py in path[2:-2]:
        x = int(px * scale)
        y = int((box["h"] - py + box["y"] - box["y"]) * scale) if False else int(py * scale)
        patch = image.crop((x - 2, y - 2, x + 3, y + 3))
        if min(patch.tobytes()) < 128:
            dark.append((px, py))
    assert not dark, f"橡皮路径上还剩 {len(dark)} 处墨迹，例如 {dark[:5]}"


def test_mask_exports_as_vector_clips(tmp_path):
    """啃掉的缺口在 PDF 里是矢量裁剪，不退化成位图；裁剪要收得干净。"""
    wide = dict(stroke([(0, 0), (40, 0), (80, 0)], width=30.0))
    bitten = dict(wide, m=[[5.0, 10.0, -12.0, 40.0, -12.0, 70.0, -12.0]])
    plain_body, _ = inkpdf.content_stream([wide], (0.0, 0.0))
    body, _ = inkpdf.content_stream([bitten], (0.0, 0.0))

    assert b"W* n" in body and b"W* n" not in plain_body
    # 裁剪收得干净，不会漏给后面的笔画（最外面那一对 q ... cm / Q 也算进去）
    assert body.count(b"Q\n") == body.count(b"q\n") + body.count(b"q ")
    assert b"Do" not in body and b"/Image" not in body  # 没有位图

    # 共线的点会被抽稀合并，所以这一条只需要一组
    assert body.count(b"W* n") == 1

    # 真正的不变量：同一组里的胶囊互不重叠。重叠了 even-odd 就会互相抵消，
    # 擦痕上就会留下没擦掉的块。
    wiggle = [4.0]
    for i in range(30):
        wiggle += [10.0 + i * 5, (-1) ** i * 6.0]
    caps = inkpdf._capsules([wiggle])
    groups = inkpdf._disjoint_groups(caps)
    assert len(groups) >= 2, "这么密的一条链不可能一组装得下"
    assert sum(len(g) for g in groups) == len(caps)  # 一段都不许丢
    for group in groups:
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                assert not inkpdf._caps_overlap(a, b), (a, b)
    assert len(inkpdf.mask_clips([wiggle], (-40.0, -40.0, 200.0, 40.0))) == len(groups)


def _ink_area(poly):
    """多边形面积，鞋带公式。"""
    total = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        total += x0 * y1 - x1 * y0
    return abs(total) / 2


def test_mask_survives_a_save_and_load(tmp_path):
    """遮罩要跟着笔画落盘，不然重开一次板啃掉的缺口又长回来了。"""
    store = BoardStore(tmp_path)
    meta = store.create_board()
    strokes = [
        {
            "id": "s0",
            "tool": "marker",
            "color": "#1b1b1f",
            "w": 30.0,
            "p": [0.0, 0.0, 1.0, 40.0, 0.0, 1.0],
            "m": [[5.0, 10.0, -12.0, 30.0, -12.0]],
        },
        {"id": "s1", "tool": "pen", "color": "#1b1b1f", "w": 3.0, "p": [0.0, 50.0, 1.0, 40.0, 50.0, 1.0]},
    ]
    store.save_board(meta, strokes)
    _, loaded = store.load_board(meta["id"])
    assert loaded[0]["m"] == [[5.0, 10.0, -12.0, 30.0, -12.0]]
    assert "m" not in loaded[1]


def test_pages_are_closed_before_their_document(tmp_path, monkeypatch):
    """关文档时不能还挂着没关的页面。

    pypdfium2 关文档时要遍历它记着的页面（一组弱引用）逐个关掉；页面要是留给垃圾
    回收去关，回收恰好在这次遍历中途发生时，集合被改动，抛
    「Set changed size during iteration」——导入 PDF、渲染页面就会随机失败
    （CI 上出现过）。所以每一页用完当场关掉，关文档时它名下一个页面都不剩。
    """
    import pypdfium2 as pdfium

    live = []
    original = pdfium.PdfDocument.close

    def spy(self, *args, **kwargs):
        live.append(sum(1 for ref in self._kids if ref() is not None and ref().raw))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pdfium.PdfDocument, "close", spy)
    pdf_here(monkeypatch)
    path = make_pdf(tmp_path / "src.pdf", sizes=((595, 842),) * 4)
    docs.probe(path)
    docs.render_page(path, 2, 300)
    docs.export(path, [wave(100, 100)], tmp_path / "out.pdf")
    assert live and all(count == 0 for count in live), live


@pytest.mark.parametrize("page", [0, 1, 2])
def test_mask_on_a_later_page_erases_the_right_part(tmp_path, page):
    """第二页以后的笔画，擦掉的地方导出后照样是空的，没擦的地方照样在。

    裁剪路径的外框原来在换算到页面坐标之后又被换算了一次。第一页的偏移是 0，看不出来；
    从第二页起外框偏到了页面外面，裁剪整个反过来：擦掉的部分留下，没擦的部分消失。
    白板上显示正常，导出的 PDF 里擦过的地方剩下一堆碎片。
    """
    import pypdfium2 as pdfium

    src = make_pdf(tmp_path / "a.pdf", sizes=((595, 842),) * 3)
    box = docs.layout(docs.probe(src)["pages"])[page]
    ox, oy = box["x"], box["y"]
    # 一笔粗横线，橡皮只擦掉中间一段
    ink = stroke([(ox + 100 + i * 10, oy + 300) for i in range(41)], width=40.0)
    chain = [20.0] + [v for i in range(11) for v in (ox + 250.0 + i * 10, oy + 300.0)]
    out = tmp_path / "out.pdf"
    docs.export_pdf(src, [dict(ink, m=[chain])], out)

    scale = 2.0
    pdf = pdfium.PdfDocument(str(out))
    try:
        image = pdf[page].render(scale=scale).to_pil().convert("L")
    finally:
        pdf.close()

    def dark(x, y):
        patch = image.crop((int(x * scale) - 2, int(y * scale) - 2, int(x * scale) + 3, int(y * scale) + 3))
        return min(patch.tobytes()) < 128

    assert all(not dark(x, 300) for x in (260, 300, 340)), "擦掉的地方导出后还有墨迹"
    assert all(dark(x, 300) for x in (130, 200, 400, 470)), "没擦的地方导出后不见了"


# ------------------------------------------------------------------ 正文字号（新文字框的默认字号）


def make_text_pdf(path, lines, size=(595, 842)):
    """一页带文字层的 PDF：``lines`` 是 ``[(字号, 文字), ...]``，从上往下排。"""
    ops = ["BT"]
    y = size[1] - 72
    for font_size, text in lines:
        ops.append(f"/F1 {font_size} Tf 1 0 0 1 72 {y} Tm ({text}) Tj")
        y -= font_size * 1.6
    ops.append("ET")
    stream = "\n".join(ops).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def test_body_size_is_the_most_common_size_on_the_page(tmp_path):
    lines = [(18, "Chapter 3")] + [(11, f"Body text line {i}") for i in range(8)] + [(8, "Page 1")]
    pdf = make_text_pdf(tmp_path / "a.pdf", lines)
    assert [page.size for page in docs.page_texts(pdf, [0, None])] == [11.0, None]


def body_right(path):
    return docs.page_texts(path, [0])[0].right


def test_the_right_edge_of_the_body_is_measured_as_the_page_is_seen(tmp_path):
    """正文写到哪里：空格不算；裁掉一条边、转了 180° 的，按看到的页面从左边量。"""
    line = "Body text that fills the whole column from the left margin to the right one"
    path = make_text_pdf(tmp_path / "a.pdf", [(18, "Chapter 3")] + [(12, line)] * 6)
    with Image.open(io.BytesIO(docs.render_page(path, 0, 1190)[0])) as page:  # 一个 pt 两个像素
        ink = page.convert("L").point(lambda value: 255 * (value < 128)).getbbox()
    right = body_right(path)
    assert right == pytest.approx(ink[2] / 2, abs=1)

    def changed(name, old, new):
        out = tmp_path / name
        out.write_bytes(path.read_bytes().replace(old, new))
        return out

    spaces = make_text_pdf(tmp_path / "spaces.pdf", [(12, line + " " * 12)] * 6)
    assert body_right(spaces) == right
    cropped = changed("crop.pdf", b"/Contents 4", b"/CropBox [50 0 595 842] /Contents 4")
    assert body_right(cropped) == pytest.approx(right - 50, abs=0.05)
    turned = changed("turn.pdf", b"/Contents 4", b"/Rotate 180 /Contents 4")
    assert body_right(turned) == pytest.approx(595 - ink[0] / 2, abs=1)


def placed_pdf(path, marks, extra=""):
    """一页 595 × 842 的 PDF，每段字自己给变换：``marks`` 是 ``[(Tf 的字号, "a b c d e f", 字), ...]``。"""
    make_text_pdf(path, [(12, "PLACEHOLDER")])
    body = " ".join(f"/F1 {size} Tf {matrix} Tm ({text}) Tj" for size, matrix, text in marks)
    data = path.read_bytes()
    start, end = data.index(b"stream\n") + 7, data.index(b"\nendstream")
    data = data[:start] + f"BT {body} ET".encode() + data[end:]
    length = len(f"BT {body} ET")
    data = re.sub(rb"/Length \d+", b"/Length %d" % length, data)
    path.write_bytes(data.replace(b"/Contents 4", extra.encode() + b" /Contents 4"))
    return path


def test_lines_of_text_say_where_they_are_and_how_big(tmp_path):
    """每段字的位置和字号；写成 1 号字再放大的，按看到的大小算。同一行里大小不同的分开。"""
    marks = [
        (24, "1 0 0 1 72 770 Tm", "Chapter 3"),
        (1, "11 0 0 11 72 700 Tm", "Body text"),
        (1, "7 0 0 7 200 700 Tm", "a small note"),
    ]
    path = placed_pdf(tmp_path / "a.pdf", [(size, matrix.removesuffix(" Tm"), text) for size, matrix, text in marks])
    lines = docs.page_marks(path, 0)["lines"]
    assert [line[3] for line in lines] == [24, 11, 7]
    assert [line[2] for line in lines] == pytest.approx([72, 142, 142], abs=0.1)  # 从页面上边量的基线
    assert [line[0] for line in lines] == pytest.approx([72, 72, 200], abs=2)
    assert lines[1][1] < 130
    assert docs.page_texts(path, [0])[0].size == 7  # 整页出现最多的字号也按看到的大小


def test_a_superscript_belongs_to_the_line_it_sits_on(tmp_path):
    marks = [
        (12, "1 0 0 1 72 700", "The first claim"),
        (6, "1 0 0 1 152 705", "12"),
        (12, "1 0 0 1 162 700", "goes on"),
    ]
    lines = docs.page_marks(placed_pdf(tmp_path / "a.pdf", marks), 0)["lines"]
    assert {line[3] for line in lines} == {12}


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_lines_on_a_turned_page_are_where_they_are_seen(tmp_path, turn):
    """页面转了以后看着正的字，按看到的位置报；这时竖着的字不算。"""
    upright = {90: "0 1 -1 0 142 72", 180: "-1 0 0 -1 523 142", 270: "0 -1 1 0 453 770"}[turn]
    marks = [(14, upright, "Reads normally"), (14, "0.7 0.7 -0.7 0.7 300 400", "Slanted")]
    [line] = docs.page_marks(placed_pdf(tmp_path / "a.pdf", marks, f"/Rotate {turn}"), 0)["lines"]
    assert line[3] == 14
    assert (line[0], line[2]) == pytest.approx((73, 142), abs=1.5)


def test_scans_and_pictures_have_no_lines(tmp_path):
    scan = make_pdf(tmp_path / "blank.pdf", sizes=((595, 842),))
    picture = tmp_path / "a.png"
    Image.new("RGB", (60, 40), "white").save(picture)
    assert (
        docs.page_marks(scan, 0)["lines"]
        == docs.page_marks(scan, 9)["lines"]
        == docs.page_marks(picture, 0)["lines"]
        == []
    )


def test_a_few_short_lines_are_not_a_body_to_align_with(tmp_path):
    path = make_text_pdf(tmp_path / "a.pdf", [(18, "Homework 3")] + [(12, f"{i}. Why?") for i in range(6)])
    assert docs.page_texts(path, [0]) == [(12.0, None)]


def test_a_scanned_page_estimates_the_size_from_its_line_height(tmp_path):
    from PIL import ImageDraw

    image = Image.new("RGB", (1200, 1700), "white")
    draw = ImageDraw.Draw(image)
    for row in range(12):
        top = 200 + row * 60
        draw.rectangle([150, top, 1050, top + 30], fill="black")  # 一行字高 30 像素
    path = tmp_path / "scan.pdf"
    image.save(path, resolution=144)  # 1200 像素宽 = 600 pt 宽
    [(size, right)] = docs.page_texts(path, [0])
    assert right is None  # 没有文字层，不知道正文到哪里
    assert 15 <= size <= 20  # 30 像素 = 15 pt 高，字号约 15 / 0.85


def test_a_blank_page_has_no_body_size(tmp_path):
    pdf = make_pdf(tmp_path / "blank.pdf", sizes=((595, 842),))
    assert docs.page_texts(pdf, [0]) == [(None, None)]


def test_ink_added_to_an_old_export_is_not_blended_like_the_highlighter(tmp_path):
    """1.3.2 导出的 PDF 里有不写混合方式的 ``/WBa100``，再批注一次导出：涂过荧光笔以后写的字还是本来的颜色。"""
    import pypdfium2 as pdfium
    from pypdf.generic import DictionaryObject, FloatObject, NameObject

    writer = pypdf.PdfWriter(clone_from=make_pdf(tmp_path / "new.pdf"))
    state = DictionaryObject({NameObject("/ca"): FloatObject(1), NameObject("/CA"): FloatObject(1)})
    for page in writer.pages:
        page["/Resources"][NameObject("/ExtGState")] = DictionaryObject({NameObject("/WBa100"): state})
    old = tmp_path / "old.pdf"
    writer.write(old)
    top = docs.layout(docs.probe(old)["pages"])[0]["y"]
    line = [v for i in range(30) for v in (100 + i * 10, top + 200, 0.5)]
    strokes = [
        {"id": "h", "tool": "highlighter", "color": "#fed031", "w": 40, "p": line},
        {"id": "m", "tool": "marker", "color": "#1971c2", "w": 12, "p": line},
    ]
    out = tmp_path / "out.pdf"
    docs.export_pdf(old, strokes, out)
    image = pdfium.PdfDocument(out)[0].render(scale=1).to_pil().convert("RGB")
    assert image.getpixel((250, 200)) == (0x19, 0x71, 0xC2)
