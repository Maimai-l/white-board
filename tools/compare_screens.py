#!/usr/bin/env python3
"""把两版的界面截图逐张比，列出所有变了的地方，新旧并排。

    python3 tools/compare_screens.py <旧的目录> <新的目录> <输出目录> [<认领文件>]

截图是 ``tests/e2e/ui_check.py`` 存下的：每个菜单、面板、对话框的每个状态一张，CI 每次都会画。
不看「该有什么」，只看「哪里和上一版不一样」：多出来的、少了的、挪了位置的、换了颜色的，没想到要检查的也在里面。

同一处变化常常出现在几十张截图里（例如顶栏的一个按钮），新旧两小块完全相同的只列一次，写明有哪些张。
输出目录里：``changes.json``（每处变化一项）、``sheet-N.png``（新旧并排，挨个看这些图）。

认领文件是合并请求的正文：每处变化要有一行说明，写成 ``- `截图名`：为什么变``，截图名可以带 ``*``。

返回值：0 没有变化或者都认领了，1 有没认领的变化，2 没法比（没有截图）。没法比不能当成没有变化。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from fnmatch import fnmatchcase
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

# 每个通道差这么多以内是抗锯齿的零头，不算变
SLACK = 12
# 同一份代码画两遍，也会有差到 55 的。最多差 PLAIN 的两种不算变（见 ``jitter``）：
# 圆角边上的零星像素，不到 FEW 个；一个字或一小段线挪了四分之一个像素（浏览器自己取整），不超过 GLYPH 大，
# 和旁边一圈平均以后只差 EVEN 以内。量过的：挪四分之一个像素最多差 57、平均后 19，挪半个像素差 111，变浅 40 平均后 21
PLAIN = 64
FEW = 16
GLYPH = (40, 24)
EVEN = 20
# 变了的像素按这么大的格子归到一起，相邻的格子算同一处
CELL = 16
MARGIN = 24
SHEET = (1500, 2400)


def jitter(old: Image.Image, new: Image.Image, gap: Image.Image, spots: int, box) -> bool:
    """这一处（变了 ``spots`` 个像素）只是画的时候的抖动，东西没有变。"""
    left, top, right, bottom = box
    if max(high for _, high in gap.crop(box).getextrema()) > PLAIN:
        return False
    if spots < FEW:
        return True
    if right - left > GLYPH[0] or bottom - top > GLYPH[1]:
        return False
    around = (max(0, left - 3), max(0, top - 3), min(old.width, right + 3), min(old.height, bottom + 3))
    was, now = (one.crop(around).filter(ImageFilter.BoxBlur(1)) for one in (old, new))
    return max(high for _, high in ImageChops.difference(was, now).getextrema()) <= EVEN


def differing(old: Image.Image, new: Image.Image) -> list:
    """两张一样大的图变了的几块，每块 (左, 上, 右, 下)。"""
    gap = ImageChops.difference(old, new)
    red, green, blue = gap.split()
    worst = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda v: 255 if v > SLACK else 0)
    if not worst.getbbox():
        return []
    # 缩小时取格子里的最大值：先按格子裁再看有没有
    wide, high = (old.width + CELL - 1) // CELL, (old.height + CELL - 1) // CELL
    marked = set()
    left, top, right, bottom = worst.getbbox()
    for y in range(top // CELL, min(high, bottom // CELL + 1)):
        for x in range(left // CELL, min(wide, right // CELL + 1)):
            if worst.crop((x * CELL, y * CELL, (x + 1) * CELL, (y + 1) * CELL)).getbbox():
                marked.add((x, y))
    found = []
    while marked:
        todo, group = [marked.pop()], []
        while todo:
            x, y = todo.pop()
            group.append((x, y))
            # 隔一格也算连着：一行字中间的空隙不拆成几处
            near = [(x + dx, y + dy) for dx in range(-2, 3) for dy in range(-2, 3) if (x + dx, y + dy) in marked]
            marked.difference_update(near)
            todo += near
        xs, ys = [x for x, _ in group], [y for _, y in group]
        area = (
            min(xs) * CELL,
            min(ys) * CELL,
            min(old.width, (max(xs) + 1) * CELL),
            min(old.height, (max(ys) + 1) * CELL),
        )
        spots = worst.crop(area)
        inner = spots.getbbox()
        box = (area[0] + inner[0], area[1] + inner[1], area[0] + inner[2], area[1] + inner[3])
        if not jitter(old, new, gap, spots.histogram()[255], box):
            found.append(box)
    return sorted(found, key=lambda box: (box[1], box[0]))


def grown(box, size) -> tuple:
    return (
        max(0, box[0] - MARGIN),
        max(0, box[1] - MARGIN),
        min(size[0], box[2] + MARGIN),
        min(size[1], box[3] + MARGIN),
    )


def compare(old: Path, new: Path) -> list:
    """每处变化一项：``{"what", "screens", "box"}``，外加新旧两小块 ``old``、``new``（图，没有的是 None）。"""
    before = {file.stem: file for file in old.glob("*.png")}
    after = {file.stem: file for file in new.glob("*.png")}
    changes: dict = {}

    def add(what, name, box, was, now):
        key = hashlib.sha256()
        for picture in (was, now):
            key.update(b"-" if picture is None else repr(picture.size).encode() + picture.tobytes())
        item = changes.setdefault(
            (what, key.hexdigest()), {"what": what, "screens": [], "box": box, "old": was, "new": now}
        )
        item["screens"].append(name)

    for name in sorted(before.keys() | after.keys()):
        was = Image.open(before[name]).convert("RGB") if name in before else None
        now = Image.open(after[name]).convert("RGB") if name in after else None
        if was is None or now is None:
            add("多了一个界面" if was is None else "少了一个界面", name, None, was, now)
        elif was.size != now.size:
            add("大小变了", name, None, was, now)
        else:
            for box in differing(was, now):
                # 只拿变了的那一块认是不是同一处：旁边的内容各张不一样
                add("变了", name, box, was.crop(box), now.crop(box))
    for item in changes.values():
        if item["box"]:
            name = item["screens"][0]
            whole = Image.open(before[name]).convert("RGB")
            area = grown(item["box"], whole.size)
            item["old"], item["new"] = whole.crop(area), Image.open(after[name]).convert("RGB").crop(area)
    return sorted(changes.values(), key=lambda item: (item["what"] == "变了", item["screens"][0], item["box"] or ()))


def sheets(changes: list, out: Path) -> int:
    """新旧并排画成几张大图，左边旧的、右边新的，编号和 changes.json 里的一样。"""
    column = SHEET[0] // 2 - 20
    pages, page, y = [], None, SHEET[1]
    for number, item in enumerate(changes, 1):
        shown = []
        for picture in (item["old"], item["new"]):
            if picture is not None:
                scale = min(1, column / picture.width, 700 / picture.height)
                picture = picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))))
            shown.append(picture)
        tall = max(picture.height for picture in shown if picture is not None) + 34
        if y + tall > SHEET[1]:
            page, y = Image.new("RGB", SHEET, "#808080"), 6
            pages.append(page)
        draw = ImageDraw.Draw(page)
        draw.text((10, y + 4), f"#{number}  {item['screens'][0]}  ({len(item['screens'])})", fill="white", font_size=15)
        for at, picture in zip((10, SHEET[0] // 2 + 10), shown):
            if picture is not None:
                page.paste(picture, (at, y + 26))
        y += tall
    for number, page in enumerate(pages, 1):
        page.save(out / f"sheet-{number}.png")
    return len(pages)


def unclaimed(changes: list, text: str) -> list:
    """没有哪一行说明能对上的变化。一行 ``- `名字` `名字`：原因`` 认领列出的几张；没写原因的不算。"""
    patterns = []
    for line in text.splitlines():
        names = re.match(r"\s*[-*]\s*((?:`[^`]+`[\s、，,]*)+)[：:]\s*\S", line)
        if names:
            patterns += re.findall(r"`([^`]+)`", names[1])
    return [one for one in changes if not all(any(fnmatchcase(s, p) for p in patterns) for s in one["screens"])]


def main(old: Path, new: Path, out: Path, claims: Path | None = None) -> int:
    for folder in (old, new):
        if not any(folder.glob("*.png")):
            print(f"{folder} 里没有截图，没法比")
            return 2
    out.mkdir(parents=True, exist_ok=True)
    changes = compare(old, new)
    pages = sheets(changes, out)
    listed = [
        {"number": i, "what": item["what"], "box": item["box"], "screens": item["screens"]}
        for i, item in enumerate(changes, 1)
    ]
    (out / "changes.json").write_text(json.dumps(listed, ensure_ascii=False, indent=1) + "\n", "utf-8")
    left = unclaimed(listed, claims.read_text("utf-8") if claims else "")
    for item in left:
        where = "" if not item["box"] else " ({},{})-({},{})".format(*item["box"])
        more = f" 等 {len(item['screens'])} 张" if len(item["screens"]) > 1 else ""
        print(f"#{item['number']} {item['what']}：{item['screens'][0]}{more}{where}")
    said = f"比了 {len(list(new.glob('*.png')))} 张，{len(listed)} 处变化"
    if claims and listed:
        said += f"，{len(left)} 处没有说明"
    print(said + (f"，并排图 {pages} 张在 {out}" if pages else ""))
    return 1 if left else 0


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        raise SystemExit(__doc__)
    raise SystemExit(main(*(Path(arg) for arg in sys.argv[1:])))
