"""看屏幕上画出来的东西：截图数墨迹，不看 ``whiteboard.state``。

审校（docs/test-audits/2026-12-18.md）发现大多数同步测试只比两边的数据：数据到了、屏幕没重画，
测试照样过。这里的函数都从截图上取像素。

写法：先等数据到了（``wait_strokes`` 之类），再调这里的函数。它们等画面停下来再量，
不等到量出来的数对为止：数据到了而画面没跟上，量出来的就是旧的，测试失败。
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image

# 黑笔（#1b1b1f）三个通道加起来是 85，选中的蓝框、灰虚线、网格都在 300 以上
DARK = 250


def settle(page):
    """等这一页把画面画完。两台设备的用例里，后面那个页面 Chromium 不跑动画帧，先放到前面来。"""
    page.bring_to_front()
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(1))))")


def shot(page, box=None):
    """截图（RGB）。``box`` 是窗口坐标 ``(x0, y0, x1, y1)``，不给就是整个窗口。

    机器忙的时候，一张截图会截到画到一半的一帧（2026-12-22 在测试 Mac 上遇到），所以截到连着两张一样为止。
    画面没有跟上数据时，两张都是旧的，测试照样失败。
    """
    settle(page)
    clip = None
    if box is not None:
        x0, y0, x1, y1 = (round(v) for v in box)
        clip = {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}
    last = None
    for _ in range(20):
        image = Image.open(BytesIO(page.screenshot(clip=clip) if clip else page.screenshot())).convert("RGB")
        if last is not None and image.tobytes() == last.tobytes():
            return image
        last = image
        settle(page)
    raise AssertionError("截了 20 张，画面一直在变")


def is_dark(r, g, b):
    return r + g + b < DARK


def is_red(r, g, b):
    """界面上的红色 #ff3b30。黑字开了次像素抗锯齿时，笔画左边有一溜橙色的点（例如 198,127,72），不能算红。"""
    return r > 220 and g < 100 and b < 100


def is_white(r, g, b):
    return min(r, g, b) > 235


def count(image, match=is_dark):
    """图上有多少个像素满足 ``match``。"""
    data = image.tobytes()
    return sum(1 for i in range(0, len(data), 3) if match(data[i], data[i + 1], data[i + 2]))


def ink(page, box, match=is_dark):
    """窗口上 ``box`` 这一块有多少个墨迹像素。"""
    return count(shot(page, box), match)


def ink_box(page, box, match=is_dark):
    """``box`` 这一块里墨迹的外框（窗口坐标 ``(x0, y0, x1, y1)``）；一点墨迹都没有时是 None。"""
    image = shot(page, box)
    mask = Image.new("L", image.size)
    data = image.tobytes()
    mask.putdata([255 if match(data[i], data[i + 1], data[i + 2]) else 0 for i in range(0, len(data), 3)])
    found = mask.getbbox()
    if found is None:
        return None
    left, top = round(box[0]), round(box[1])
    return (found[0] + left, found[1] + top, found[2] + left, found[3] + top)


def close(a, b, tolerance=2):
    """两个外框的四边都对得上（``tolerance`` 个像素以内）。"""
    return a is not None and b is not None and all(abs(x - y) <= tolerance for x, y in zip(a, b))


def moved(box, dx, dy):
    return (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)


def carry(source, target, box):
    """``source`` 这台设备窗口上的 ``box``，在 ``target`` 那台设备的窗口上是哪一块（两边看同一处白板）。"""
    to_world = "([x, y]) => whiteboard.toWorld(x, y)"
    to_client = """([x, y]) => { const r = document.getElementById('stage').getBoundingClientRect();
      const [sx, sy] = whiteboard.viewport.toScreen(x, y); return [sx + r.left, sy + r.top]; }"""
    x0, y0 = target.evaluate(to_client, source.evaluate(to_world, [box[0], box[1]]))
    x1, y1 = target.evaluate(to_client, source.evaluate(to_world, [box[2], box[3]]))
    return (x0, y0, x1, y1)


# ------------------------------------------------------------------ 文档板的页

# 每页一种颜色，截图上一眼认得出是第几页
PAGE_COLORS = [
    (250, 205, 205),
    (205, 235, 205),
    (200, 215, 250),
    (250, 235, 180),
    (230, 205, 245),
    (190, 235, 240),
]


def colored_pdf(pages, size=(595, 842)):
    """一份 PDF：第几页就整页涂成 :data:`PAGE_COLORS` 里的第几种颜色。"""
    images = [Image.new("RGB", size, PAGE_COLORS[i]) for i in range(pages)]
    buffer = BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=72)
    return buffer.getvalue()


def _page_label(pixel):
    """这个像素属于第几页（从 1 起）；``"空白"`` 是白纸，``"墨"`` 是笔迹，``None`` 是纸外面。"""
    near = [max(abs(a - b) for a, b in zip(pixel, color)) for color in PAGE_COLORS]
    if min(near) <= 8:
        return near.index(min(near)) + 1
    if sum(pixel) < 450:
        return "墨"
    # 纸外面是灰的（#e5e5ea，靠近纸的地方叠着投影，更深一点）；空白页是白底加偏蓝的格线
    return None if max(pixel) <= 236 and max(pixel) - min(pixel) <= 8 else "空白"


def pages_drawn(page, x, top=60, bottom=None):
    """窗口上 x 这一列从上到下画着哪几页：``[(第几页 | "空白", 上沿, 下沿), …]``。

    页和页之间是纸外的底色；一段纸里占多数的颜色算它的颜色（笔迹、格线、投影不影响）。
    ``top``、``bottom`` 让开上面的顶栏和触摸设备底部的工具栏：头尾两页可能只量到露出来的部分。
    """
    bottom = bottom or page.viewport_size["height"] - 90
    image = shot(page, (x, top, x + 1, bottom))
    out = []
    run = []
    for y in range(image.height + 1):
        label = _page_label(image.getpixel((0, y))) if y < image.height else None
        if label is not None:
            run.append(label)
            continue
        if len(run) > 40:  # 投影只有十几个像素高，不是纸
            out.append((max(set(run), key=run.count), top + y - len(run), top + y))
        run = []
    return out


def numbers(drawn):
    return [label for label, _top, _bottom in drawn]
