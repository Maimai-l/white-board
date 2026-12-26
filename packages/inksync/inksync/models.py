"""白板数据模型与线上数据的校验。

内存 / WebSocket / 磁盘三处共用同一套字段命名，区别只在于落盘时 ``p``
（点数组）会被 :mod:`inksync.codec` 压成 base64 字符串。

笔画（stroke）::

    {"id": "c3f1-17", "tool": "pen", "color": "#1b1b1f", "w": 3.0,
     "p": [x, y, pressure, ...], "n": 42, "dev": "ipad"}

``n`` 是服务端分配的层叠序号，客户端按 ``n`` 升序绘制，撤销「擦除」时
用原始 ``n`` 复原，保证前后关系不会错乱。

白板元数据（文件格式 2，见 docs/design/inksync-interface.zh-CN.md 第 5 节）::

    {"id", "name", "created", "updated",
     "canvas": {"mode": "infinite" | "column" | "fixed", "width", "height"},
     "background": {"pattern": "grid", "paper": "#ffffff"},
     "layers": [{"src", "x", "y", "width", "height"?, "z"?, "sheet"?}],
     "data": {...},
     "moves": [...]}      # 整块挪过内容时才有，见 moves.py
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Union

from . import kinds
from .moves import sanitize_moves

log = logging.getLogger(__name__)

CANVAS_MODES = ("infinite", "column", "fixed")
PATTERNS = ("blank", "grid", "lines", "dots")
TOOLS = ("pen", "marker", "highlighter")
# 文字框也存成一笔「笔画」（tool 为 text），这样层叠顺序、增删改、撤销、同步、套索、存盘都走
# 同一条路。p 只放框的左上角和右下角两个点（压感位是 0），字在 x 字段里。见 docs/format.md。
TEXT_TOOL = "text"
# 读文件、收操作时的上限。在页面里打字到 20000 个为止（text-tool.js），两边合起来可以更长：不能为了上限丢字
MAX_TEXT_CHARS = 200_000
MIN_FONT_SIZE = 1.0
MAX_FONT_SIZE = 4000.0
MIN_LINE_SPACING = 1.0
MAX_LINE_SPACING = 20000.0
MIN_TEXT_BOX = 1.0

MAX_POINTS_PER_STROKE = 20000
# 遮罩的上限，按**总胶囊段数**算，和前端一个口径。
#
# 以前这里是「最多 64 条链、每条链最多 256 个点」，而前端管的是总段数
# （stroke.js 的 MASK_LIMIT，400 段，超了就抽稀或落实成切分）。两个口径对不上，
# 前端合法的遮罩到这里会被悄悄截断：真机录像里一次擦除攒出 113 条链，截到 64，
# 43% 的擦除就这么没了。截断的结果既广播给对端，也顺着回执盖回发送端自己，
# 所以那边刚擦掉的墨过一会儿自己又回来一部分——看上去像随机，其实是这一刀。
#
# 现在按总段数算，数值放在前端上限之上留出版本差的余量；
# tests/test_models.py 里有用例把两边钉在一起，防止再次跑偏。
MAX_MASK_SEGMENTS = 1024
MIN_WIDTH = 0.5
MAX_WIDTH = 96.0

MAX_NAME = 64
# 画布宽高和图层坐标的上限，只防坏数据（无穷大、乱码）。文档板把每一页从上往下排成一张长画布：
# 最多 400 页，每页最高 14400 pt（PDF 允许的最大页面），加上页间距约 580 万，这里留到一千万。
# 以前是 10 万，一百来页的 A4 就超了，教材导入时被当成不合法拒掉。
MAX_CANVAS = 10_000_000.0
# 收操作时坐标的上限。再远的页面分不清相邻的格子（浮点数的整数到 2^53 为止），循环停不下来，文件也存不准
# （codec 按 1/8 取整）。手动缩小、平移到不了这么远。读文件时不查：旧文件里真有的话照常打开
MAX_COORD = 1e15
MAX_LAYERS = 1000
MAX_SRC = 512
MAX_DATA_BYTES = 16 * 1024
# 1.0.x 笔记的页宽，现在是 column 画布的宽度
NOTE_WIDTH = 1000.0
# 1.0.x 文档板的页间距，和 whiteboard/docs.py 的 PAGE_GAP 相同
DOC_PAGE_GAP = 24.0

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# 笔画 id：客户端生成，允许 . 和 :
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
# 白板 id：同时是文件名，只允许字母、数字、- 和 _
BOARD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SPACE_RE = re.compile(r"^[a-z0-9-]{0,32}$")
# 1.0.x 固定连接用的名字，保留给白板应用的兼容层
PINNED_ID_RE = BOARD_ID_RE

# 可以通过 meta 操作修改的字段
EDITABLE = ("name", "background", "layers", "data")


def now() -> float:
    return time.time()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def clamp(value: float, low: float, high: float) -> float:
    return low if value < low else (high if value > high else value)


def is_number(value: Any) -> bool:
    """有限的数。布尔值在 Python 里是 int 的子类，要单独排除；NaN 和无穷大
    存盘编码时会出错（codec 要把它们转成整数），发给浏览器时 JSON.parse 也读不了。"""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # 忽略：当成不合格的数丢掉；JSON 里能写几百位的整数，放不进浮点数
        return False


def _seconds(raw: Any, default: float) -> float:
    """元数据里的时刻。坏了的换成 ``default``；无穷大和 NaN 也算坏：写进 JSON 后浏览器整条读不了。"""
    try:
        value = float(raw)
    except (OverflowError, TypeError, ValueError):  # 忽略：见上面的说明
        return default
    return value if math.isfinite(value) else default


def parse_json(text: Union[str, bytes]) -> Any:
    """读别处发来的 JSON，读不了一律是 ValueError。嵌套几万层的（不到 100 KB 就能写出来）
    ``json.loads`` 报的是 RecursionError，不接住的话一条请求答 500，一条同步消息断开连接。"""
    try:
        return json.loads(text)
    except RecursionError as exc:
        raise ValueError("JSON 嵌套太深") from exc


def well_formed(text: str) -> str:
    """半个表情（落单的代理项）写不成 UTF-8，留着它整块白板都存不下来：换成占同样长度的「�」，后面的位置不动。"""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def is_board_id(value: Any) -> bool:
    return isinstance(value, str) and bool(BOARD_ID_RE.match(value))


# ------------------------------------------------------------------ 元数据的各部分


def sanitize_canvas(raw: Any) -> Optional[Dict[str, Any]]:
    """画布；不合法时返回 None（调用方决定是报错还是用默认值）。"""
    if not isinstance(raw, dict):
        return None
    mode = raw.get("mode", "infinite")
    if mode == "infinite":
        return {"mode": "infinite"}

    def size(key: str) -> Optional[float]:
        value = raw.get(key)
        if not is_number(value) or not 1 <= float(value) <= MAX_CANVAS:
            return None
        return round(float(value), 2)

    if mode == "column":
        width = size("width")
        return None if width is None else {"mode": "column", "width": width}
    if mode == "fixed":
        width, height = size("width"), size("height")
        if width is None or height is None:
            return None
        return {"mode": "fixed", "width": width, "height": height}
    return None


def sanitize_background(raw: Any) -> Dict[str, Any]:
    """背景。1.0.x 的字符串形式（"grid"）照样接受。"""
    if isinstance(raw, str):
        raw = {"pattern": raw}
    if not isinstance(raw, dict):
        raw = {}
    pattern = raw.get("pattern", "grid")
    if pattern not in PATTERNS:
        pattern = "grid"
    out: Dict[str, Any] = {"pattern": pattern}
    paper = raw.get("paper")
    if isinstance(paper, str) and _COLOR_RE.match(paper):
        out["paper"] = paper.lower()
    return out


def default_allow_src(src: str) -> bool:
    """同源的绝对路径：以一个 / 开头，不含 ..、反斜杠和协议名。"""
    if not src.startswith("/") or src.startswith("//"):
        return False
    if "\\" in src or ":" in src.split("?", 1)[0]:
        return False
    path = src.split("?", 1)[0]
    return not any(part in (".", "..") for part in path.split("/"))


def sanitize_layer(raw: Any, allow_src: Callable[[str], bool] = default_allow_src) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    src = raw.get("src")
    out: Dict[str, Any] = {}
    if src is None and raw.get("sheet") is True:
        pass  # 只有纸张、没有图片的层：文档板上用户加的空白页
    else:
        if not isinstance(src, str) or not src or len(src) > MAX_SRC:
            return None
        if any(ord(ch) < 32 for ch in src) or well_formed(src) != src or not allow_src(src):
            return None
        out["src"] = src
    for key in ("x", "y"):
        value = raw.get(key, 0)
        if not is_number(value) or abs(float(value)) > MAX_CANVAS:
            return None
        out[key] = round(float(value), 2)
    width = raw.get("width")
    if not is_number(width) or not 1 <= float(width) <= MAX_CANVAS:
        return None
    out["width"] = round(float(width), 2)
    height = raw.get("height")
    if height is not None:
        if not is_number(height) or not 1 <= float(height) <= MAX_CANVAS:
            return None
        out["height"] = round(float(height), 2)
    if raw.get("z") == "above":
        out["z"] = "above"
    if raw.get("sheet") is True:
        out["sheet"] = True
    return out


def sanitize_layers(raw: Any, allow_src: Callable[[str], bool] = default_allow_src) -> Optional[List[Dict[str, Any]]]:
    """图片层；任何一项不合法时整份返回 None，不悄悄丢掉其中几项。"""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_LAYERS:
        return None
    out: List[Dict[str, Any]] = []
    for item in raw:
        layer = sanitize_layer(item, allow_src)
        if layer is None:
            return None
        out.append(layer)
    return out


def sanitize_data(raw: Any) -> Optional[Dict[str, Any]]:
    """使用者自己的字段：JSON 对象，序列化后不超过 16 KB。不合法时返回 None。"""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        return None
    try:
        text = well_formed(json.dumps(raw, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError):  # 忽略：校验输入，返回 None 由调用方当作不合法拒掉
        return None
    if len(text.encode("utf-8")) > MAX_DATA_BYTES:
        return None
    return json.loads(text)


def sanitize_name(raw: Any) -> str:
    return well_formed(raw).strip()[:MAX_NAME] if isinstance(raw, str) else ""


def merge_data(current: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """``data`` 按键合并：出现的键替换，值为 None 的键删除，其余不变。"""
    merged = dict(current)
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


# ------------------------------------------------------------------ 元数据


def sanitize_meta(raw: Dict[str, Any], allow_src: Callable[[str], bool] = default_allow_src) -> Dict[str, Any]:
    """把磁盘或索引里的元数据收敛到合法范围。不合法的部分换成默认值，不抛错：
    文件里的元数据坏了一项，白板照样要能打开。"""
    if not isinstance(raw, dict):
        raw = {}
    if "canvas" not in raw and ("kind" in raw or "underlay" in raw or isinstance(raw.get("background"), str)):
        raw = convert_v1_meta(raw)

    board_id = raw.get("id")
    if not is_board_id(board_id):
        board_id = new_id()
    created = _seconds(raw.get("created"), now())
    updated = _seconds(raw.get("updated"), created)

    meta: Dict[str, Any] = {
        "id": board_id,
        "name": sanitize_name(raw.get("name")),
        "created": created,
        "updated": updated,
        "canvas": sanitize_canvas(raw.get("canvas", {"mode": "infinite"})) or {"mode": "infinite"},
        "background": sanitize_background(raw.get("background")),
        "layers": sanitize_layers(raw.get("layers"), allow_src) or [],
        "data": sanitize_data(raw.get("data")) or {},
    }
    moved = sanitize_moves(raw.get("moves"))
    if moved:
        meta["moves"] = moved
    return meta


def new_board_meta(
    board_id: Optional[str] = None,
    spec: Optional[Dict[str, Any]] = None,
    allow_src: Callable[[str], bool] = default_allow_src,
) -> Dict[str, Any]:
    """按 ``create`` 的内容建一份新元数据；内容不合法时抛 ValueError。"""
    spec = spec or {}
    if not isinstance(spec, dict):
        raise ValueError("create 必须是对象")
    canvas = sanitize_canvas(spec.get("canvas", {"mode": "infinite"}))
    if canvas is None:
        raise ValueError("canvas 不合法")
    layers = sanitize_layers(spec.get("layers"), allow_src)
    if layers is None:
        raise ValueError("layers 不合法")
    data = sanitize_data(spec.get("data"))
    if data is None:
        raise ValueError("data 不合法")
    stamp = now()
    return {
        "id": board_id or new_id(),
        "name": sanitize_name(spec.get("name")),
        "created": stamp,
        "updated": stamp,
        "canvas": canvas,
        "background": sanitize_background(spec.get("background")),
        "layers": layers,
        "data": data,
    }


def apply_meta_patch(
    meta: Dict[str, Any], patch: Any, allow_src: Callable[[str], bool] = default_allow_src
) -> Optional[Dict[str, Any]]:
    """把 meta 操作的 ``patch`` 合进 ``meta``，返回新的元数据；patch 不合法时返回 None。

    只处理可修改的字段（:data:`EDITABLE`），其余键忽略。"""
    if not isinstance(patch, dict):
        return None
    merged = dict(meta)
    if "name" in patch:
        if not isinstance(patch["name"], str):
            return None
        merged["name"] = sanitize_name(patch["name"])
    if "background" in patch:
        merged["background"] = sanitize_background(patch["background"])
    if "layers" in patch:
        layers = sanitize_layers(patch["layers"], allow_src)
        if layers is None:
            return None
        merged["layers"] = layers
    if "data" in patch:
        if not isinstance(patch["data"], dict):
            return None
        data = sanitize_data(merge_data(meta.get("data") or {}, patch["data"]))
        if data is None:
            return None
        merged["data"] = data
    return merged


# ------------------------------------------------------------------ 1.0.x 元数据


def doc_extent(pages: Any, gap: float = DOC_PAGE_GAP) -> Optional[Dict[str, float]]:
    """1.0.x 文档板各页自上而下排列（横向按最宽的一页居中）之后的外框。"""
    if not isinstance(pages, list) or not pages:
        return None
    sizes = []
    for page in pages:
        if not isinstance(page, (list, tuple)) or len(page) != 2 or not all(is_number(v) for v in page):
            return None
        if page[0] <= 0 or page[1] <= 0:
            return None
        sizes.append((float(page[0]), float(page[1])))
    width = max(w for w, _ in sizes)
    height = sum(h for _, h in sizes) + gap * (len(sizes) - 1)
    return {"width": width, "height": height}


def convert_v1_meta(raw: Dict[str, Any]) -> Dict[str, Any]:
    """1.0.x 的元数据换成现在的字段（见 docs/design/inksync-redesign.zh-CN.md 4.6 节）。

    白板应用自己的字段（folder、app、doc）移进 ``data``；文档页的图片层由白板应用
    的 ``convert_meta`` 钩子补上，这里只定画布。
    """
    out: Dict[str, Any] = {key: raw[key] for key in ("id", "name", "created", "updated") if key in raw}
    kind = raw.get("kind", "board")
    data: Dict[str, Any] = {}
    if kind == "note":
        out["canvas"] = {"mode": "column", "width": NOTE_WIDTH}
    elif kind == "doc" and isinstance(raw.get("doc"), dict):
        extent = doc_extent(raw["doc"].get("pages"))
        out["canvas"] = {"mode": "fixed", **extent} if extent else {"mode": "infinite"}
        data["doc"] = raw["doc"]
    else:
        out["canvas"] = {"mode": "infinite"}
    out["background"] = raw.get("background", "grid")
    underlay = raw.get("underlay")
    if isinstance(underlay, dict) and "src" in underlay:
        out["layers"] = [{"src": underlay.get("src"), "x": 0, "y": 0, "width": underlay.get("width")}]
    for key in ("folder", "app"):
        value = raw.get(key)
        if isinstance(value, str) and value:
            data[key] = value
    if isinstance(raw.get("data"), dict):
        data = {**raw["data"], **data}
    out["data"] = data
    return out


# ------------------------------------------------------------------ 笔画


def _layer_number(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 1 << 40 else None


def _group(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and _ID_RE.match(value) else None


def _lock(value: Any) -> Optional[int]:
    return 1 if value in (1, True) else None


# 分组和锁定：``grp`` 是组的编号，编号一样的是一组；``lock`` 是 1 表示锁定。只有 ``tag`` 操作改它们，``update``
# 不改：一台挪、另一台同时取消分组，谁先到结果都一样；旧版本的页面不认识这两项，发来的 ``update`` 里没有，也不会丢。
MARKS: Dict[str, Callable[[Any], Any]] = {"grp": _group, "lock": _lock}
# 每种内容都能有的可选字段：名字 → 校验，返回要存的值，不要这一项时返回 None。加一项只改这里和页面那边的
# web/kinds.js，各种内容的校验和存盘都不用改；只有某一种才有的写在那一种里。
COMMON: Dict[str, Callable[[Any], Any]] = {"n": _layer_number, **MARKS}


def sanitize_stroke(raw: Any) -> Optional[Dict[str, Any]]:
    """校验一笔（一样内容），非法数据返回 ``None`` 而不是抛错（一条坏数据不该断开连接）。"""
    if not isinstance(raw, dict):
        return None
    stroke_id = raw.get("id")
    if not isinstance(stroke_id, str) or not _ID_RE.match(stroke_id):
        return None
    stroke = kinds.of(raw).clean(raw)
    if stroke is None:
        return None
    for key, check in COMMON.items():
        value = check(raw.get(key))
        if value is not None:
            stroke[key] = value
    return stroke


def clean_color(raw: Dict[str, Any]) -> str:
    color = raw.get("color", "#1b1b1f")
    return color if isinstance(color, str) and _COLOR_RE.match(color) else "#1b1b1f"


def clean_device(raw: Dict[str, Any]) -> str:
    device = raw.get("dev", "")
    return well_formed(device[:16]) if isinstance(device, str) else ""


def clean_points(raw: Any) -> Optional[List[float]]:
    """点列 ``[x, y, 压感, ...]``；有一个数不合法就整个不要，返回 None。"""
    if not isinstance(raw, list) or len(raw) < 3:
        return None
    if len(raw) % 3 != 0 or len(raw) > MAX_POINTS_PER_STROKE * 3:
        return None
    points: List[float] = []
    for value in raw:
        if not is_number(value):
            return None
        points.append(float(value))
    return points


def sanitize_ink(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """校验一笔笔迹（钢笔、马克笔、荧光笔）。"""
    points = clean_points(raw.get("p"))
    if points is None:
        return None
    tool = raw.get("tool", "pen")
    if tool not in TOOLS:
        tool = "pen"
    try:
        width = float(raw.get("w", 3.0))
    except (OverflowError, TypeError, ValueError):  # 忽略：笔画里坏了的笔宽换成默认值，笔画照样保留
        width = 3.0
    if math.isnan(width):
        width = 3.0  # NaN 比较全是 False，clamp 会原样放行
    stroke = {
        "id": raw["id"],
        "tool": tool,
        "color": clean_color(raw),
        "w": clamp(width, MIN_WIDTH, MAX_WIDTH),
        "p": points,
        "dev": clean_device(raw),
    }
    mask = sanitize_mask(raw.get("m"))
    if mask:
        stroke["m"] = mask
    # 橡皮切出来的端头：1 = 起点是切口，2 = 终点是切口，画平口而不是圆笔尖
    cut = raw.get("cut")
    if isinstance(cut, int) and not isinstance(cut, bool) and 1 <= cut <= 3:
        stroke["cut"] = cut
    return stroke


def _too_far(values: Any) -> bool:
    return any(abs(value) > MAX_COORD for value in values)


def _too_large(stroke: Dict[str, Any]) -> bool:
    """不认识的种类，自己的字段太大：收下了，页面撤销清空时就发不回来（一条消息最多 8 MB）。认识的种类各有各的
    上限。只管收到的：文件里已经有的照样读、照样存。"""
    if not is_unknown(stroke):
        return False
    own = {key: value for key, value in stroke.items() if key not in _BASIC_FIELDS}
    if len(json.dumps(own, ensure_ascii=False, separators=(",", ":")).encode()) <= MAX_OWN_BYTES:
        return False
    log.warning(
        "models.incoming_stroke：%s %s 自己的字段超过 %d 字节，不收", stroke["tool"], stroke["id"], MAX_OWN_BYTES
    )
    return True


def incoming_stroke(raw: Any) -> Optional[Dict[str, Any]]:
    """收到的操作里的一笔：:func:`sanitize_stroke`，再加上坐标不能大得离谱。"""
    stroke = sanitize_stroke(raw)
    if stroke is None or _too_large(stroke):
        return None
    mask = stroke.get("m", ()) if kinds.of(stroke).erasable else ()
    if _too_far(stroke["p"]) or any(_too_far(chain) for chain in mask):
        return None
    return stroke


def incoming_strokes(raw: Any) -> Optional[List[Dict[str, Any]]]:
    """收到的操作里的全部笔画；不是列表、有一笔不合法时返回 None，不悄悄丢掉其中几笔。"""
    if not isinstance(raw, list):
        return None
    strokes = []
    for item in raw:
        stroke = incoming_stroke(item)
        if stroke is None:
            return None
        strokes.append(stroke)
    return strokes


def incoming_masks(raw: Any) -> Optional[List[Tuple[str, List[List[float]]]]]:
    """收到的 ``mask`` 操作里的 ``(编号, 遮罩)``；有一项不合法时返回 None。段数超过上限的照旧截断。"""
    if not isinstance(raw, list):
        return None
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return None
        chains = item.get("m")
        if chains is None:
            chains = []
        if not isinstance(chains, list):
            return None
        for chain in chains:
            if not isinstance(chain, list) or len(chain) < 5 or len(chain) % 2 == 0:
                return None
            if not all(is_number(value) for value in chain) or chain[0] <= 0 or _too_far(chain):
                return None
        out.append((item["id"], sanitize_mask(chains)))
    return out


def incoming_tags(raw: Any) -> Optional[List[Dict[str, Any]]]:
    """收到的 ``tag`` 操作里的每一项 ``{"id", "grp"?, "lock"?}``，只有给了的才改，``None`` 是去掉；有一项不合法时
    返回 None。"""
    if not isinstance(raw, list) or not raw:
        return None
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not _ID_RE.match(item["id"]):
            return None
        tag = {"id": item["id"]}
        for key, check in MARKS.items():
            if key not in item:
                continue
            tag[key] = check(item[key])
            if tag[key] is None and item[key] is not None:
                return None
        out.append(tag)
    return out


def with_tag(stroke: Dict[str, Any], tag: Mapping[str, Any]) -> Dict[str, Any]:
    """``stroke`` 的分组和锁定照 ``tag`` 改；返回新的一份，``tag`` 里没有的照旧。"""
    out = dict(stroke)
    for key in MARKS:
        if tag.get(key, out.get(key)) is None:
            out.pop(key, None)
        else:
            out[key] = tag.get(key, out.get(key))
    return out


def with_marks_of(stroke: Dict[str, Any], old: Mapping[str, Any]) -> Dict[str, Any]:
    """``stroke`` 的分组和锁定照 ``old`` 的，不管它自己带了什么。"""
    return with_tag(stroke, {key: old.get(key) for key in MARKS})


def utf16_length(text: str) -> int:
    """字有多长，按 UTF-16 数（和页面里的 ``length`` 一样，一个表情占两个）。文字框里的位置都是这个单位。"""
    return len(text) + sum(ch > "\uffff" for ch in text)


def _offsets(raw: Any, length: int, pairs: bool) -> List[int]:
    """校验字里的位置列表（UTF-16）：整数、递增、在 0..length 之内。不合法整个丢掉，不猜。"""
    if not isinstance(raw, list) or not raw:
        return []
    if pairs and len(raw) % 2:
        return []
    out: List[int] = []
    for value in raw[: 2 * MAX_TEXT_CHARS]:
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= length:
            return []
        out.append(value)
    if pairs:
        last = -1
        for start, end in zip(out[0::2], out[1::2]):
            if start < last or end <= start:
                return []
            last = end
        return out
    if any(b <= a for a, b in zip(out, out[1:])) or out[0] == 0 or out[-1] >= length:
        return []
    return out


def sanitize_text(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """校验文字框。和笔画同样的原则：坏数据丢掉或换成默认值，不抛错。

    字段（docs/format.md「文字框」）：``p`` 是框的两个角 ``[x0, y0, 0, x1, y1, 0]``；
    ``x`` 是字（换行符是硬换行）；``fs`` 是字号（世界单位）；``lh`` 是行距（世界单位），
    没有就按字号；``b`` 是粗体的区间
    ``[起, 止, ...]``；``br`` 是最后排版的设备算出的自动换行位置，导出照它分行。
    ``b`` 和 ``br`` 按 UTF-16 数，不是 Python 的下标：要切 ``x`` 先换算（whiteboard/textpdf.py）。"""
    points = raw.get("p")
    if not isinstance(points, list) or len(points) != 6 or not all(is_number(v) for v in points):
        return None
    x0, y0, x1, y1 = (float(points[0]), float(points[1]), float(points[3]), float(points[4]))
    left, right = min(x0, x1), max(x0, x1)
    top, bottom = min(y0, y1), max(y0, y1)
    right = max(right, left + MIN_TEXT_BOX)
    bottom = max(bottom, top + MIN_TEXT_BOX)
    text = raw.get("x", "")
    if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
        return None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = well_formed(text)
    size = raw.get("fs", 18.0)
    if not is_number(size):
        size = 18.0
    stroke: Dict[str, Any] = {
        "id": raw["id"],
        "tool": TEXT_TOOL,
        "color": clean_color(raw),
        "w": 1.0,
        "p": [left, top, 0.0, right, bottom, 0.0],
        "dev": clean_device(raw),
        "x": text,
        "fs": clamp(float(size), MIN_FONT_SIZE, MAX_FONT_SIZE),
    }
    spacing = raw.get("lh")
    if is_number(spacing) and MIN_LINE_SPACING <= spacing <= MAX_LINE_SPACING:
        stroke["lh"] = float(spacing)  # 不合法的不夹到范围里：行距错得离谱，不如照字号来
    length = utf16_length(text)
    bold = _offsets(raw.get("b"), length, pairs=True)
    if bold:
        stroke["b"] = bold
    if raw.get("aw") in (1, True):
        stroke["aw"] = 1  # 自动宽度：点一下打的字，只在换行符处换行，框跟着字变宽
    else:
        breaks = _offsets(raw.get("br"), length, pairs=False)
        if breaks:
            stroke["br"] = breaks
    return stroke


# 不认识的种类里，一个字段最多套这么多层：套得太深的，存盘时 Python 会报错，整块白板都存不了
MAX_DEPTH = 32
# 收到的一样，自己的字段写成 JSON 最多这么多字节。页面超过 3.9 MB 就不带着发（ops.js 的 fitted）
MAX_OWN_BYTES = 5_000_000


def _storable(value: Any, depth: int = 0) -> Any:
    """不认识的字段：原样返回，只把不成对的代理项换掉。存不进文件的抛 ValueError。"""
    if isinstance(value, str):
        return well_formed(value)
    if value is None or isinstance(value, bool) or is_number(value):
        return value
    if isinstance(value, (list, dict)) and depth < MAX_DEPTH:
        if isinstance(value, list):
            return [_storable(item, depth + 1) for item in value]
        return {well_formed(str(key)): _storable(item, depth + 1) for key, item in value.items()}
    raise ValueError("a field that cannot be saved")


def sanitize_unknown(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """以后的版本才有的种类：每一种都有的字段照笔迹校验（笔宽不夹到笔的范围里），别的原样留着，``m`` 和
    ``cut`` 也是：不知道它们在那一种里是什么意思。

    页面不画它，导出跳过它，但挪页面、撤销、存盘都带着，更新的版本再打开时一个字段不少。
    没有自己的字段的不算：那只是写错了的 ``tool``，当成钢笔。
    """
    stroke = sanitize_ink(raw)
    tool = raw.get("tool")
    # 下划线开头的名字留给页面记自己算出来的东西（外框、路径），不收
    kept = [key for key in raw if key not in _BASIC_FIELDS and key not in COMMON and not str(key).startswith("_")]
    own = [key for key in kept if key not in _INK_FIELDS]
    if stroke is None or not own or not isinstance(tool, str) or not _ID_RE.match(tool):
        return stroke
    stroke = {**{key: value for key, value in stroke.items() if key in _BASIC_FIELDS}, "tool": tool}
    if is_number(raw.get("w")):
        stroke["w"] = float(raw["w"])
    try:
        stroke.update(_storable({key: raw[key] for key in kept}))
    except ValueError as exc:
        log.warning("models.sanitize_unknown：%s %s 不收：%s", tool, raw["id"], exc)
        return None
    return stroke


# 每一种都有的字段，和笔迹也有的字段；不认识的种类多出来的才是它自己的
_BASIC_FIELDS = frozenset(("id", "tool", "color", "w", "p", "dev", "n"))
_INK_FIELDS = _BASIC_FIELDS | {"m", "cut"}
INK = kinds.Kind("ink", TOOLS, sanitize_ink, fields=("cut", "m"), file_version=2)
TEXT = kinds.Kind("text", (TEXT_TOOL,), sanitize_text, fields=("x", "fs", "lh", "b", "br", "aw"), file_version=3)
kinds.register(INK)
kinds.register(TEXT)
UNKNOWN = kinds.Kind("unknown", (kinds.ANY,), sanitize_unknown, fields=None, file_version=None)
kinds.register(UNKNOWN)


def is_unknown(stroke: Mapping[str, Any]) -> bool:
    """这一版不认识的种类，字段都原样留着。"""
    return kinds.of(stroke) is UNKNOWN


def with_own_fields(stroke: Dict[str, Any], known: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """收到的一笔要换掉（或者撤销清空时放回）``known``。

    ``known`` 是这一版不认识的种类，发来的却缺字段：发它的是 1.3.3 和更早的页面，或者读了那种页面存的缓存，
    它只记得笔迹和文字框也有的那几项（``x``、``fs`` 这样的）。缺哪个就照 ``known`` 补哪个：这一版的页面不会去掉
    不认识的字段。一个自己的字段都没有的，校验完就成了钢笔，只取它的位置和颜色。"""
    if known is None or not is_unknown(known):
        return stroke
    if is_unknown(stroke):
        return {**known, **stroke} if stroke["tool"] == known["tool"] else stroke
    log.warning("models.with_own_fields：%s %s 发来时没有自己的字段，照原来的留着", known["tool"], known["id"])
    return {**known, **{key: stroke[key] for key in ("p", "color", "dev", *COMMON) if key in stroke}}


def with_needed(raw: Any, known: Optional[Dict[str, Any]]) -> Any:
    """收到的一笔（还没校验）缺这一种一定有的那几项（``Kind.needs``）时，照 ``known`` 补齐，只取它的位置和颜色。

    发它的是 1.3.3 和更早的页面：不认识这一种，只记得笔迹也有的那几项。不补的话校验不过，和它一起挪的
    笔迹也挪不了。这一版的页面总是带着，缺的只会是可选的那几项，那是真的去掉了，不补。"""
    if known is None or not lost_needed(raw) or raw.get("tool") != known["tool"]:
        return raw
    log.warning("models.with_needed：%s %s 发来时没有自己的字段，照原来的留着", known["tool"], known["id"])
    return {**known, **{key: raw[key] for key in ("p", "color", "dev", *COMMON) if key in raw}}


def lost_needed(raw: Any) -> bool:
    """收到的 ``raw`` 是有必填字段的一种，那几项却一个都不在。"""
    needs = kinds.of(raw).needs if isinstance(raw, dict) else ()
    return bool(needs) and not any(key in raw for key in needs)


def lost_own_fields(raw: Any, stroke: Dict[str, Any]) -> bool:
    """收到的 ``raw`` 是不认识的种类，自己的字段却都不在了，校验成了 ``stroke``（钢笔）。有原来的那份才补得回来。"""
    return is_unknown(raw) and isinstance(raw.get("tool"), str) and not is_unknown(stroke)


def sanitize_mask(raw: Any) -> List[List[float]]:
    """遮罩：``[[半径, x0, y0, x1, y1, ...], ...]``，橡皮啃掉的那几块。

    比笔细的橡皮切不断截面，只能啃；啃出来的形状用胶囊记下来，渲染和导出时
    从轮廓里裁掉。非法数据整条丢掉而不是抛错，和 sanitize_stroke 一个原则。
    """
    if not isinstance(raw, list):
        return []
    out: List[List[float]] = []
    budget = MAX_MASK_SEGMENTS
    for chain in raw:
        if budget <= 0:
            break
        if not isinstance(chain, list) or len(chain) < 5 or len(chain) % 2 == 0:
            continue
        # 一条链 [r, x0, y0, x1, y1, ...]：点数是 (len-1)/2，段数比点数少一个
        values: List[float] = []
        for value in chain[: budget * 2 + 3]:
            if not is_number(value):
                break
            values.append(float(value))
        else:
            if values[0] > 0:
                out.append(values)
                budget -= max(1, (len(values) - 3) // 2)
    return out


def sanitize_ids(raw: Any) -> List[str]:
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    for value in raw:
        if isinstance(value, str) and _ID_RE.match(value):
            out.append(value)
    return out
