//! 板上的一样东西：一笔，或者一个文字框。
//!
//! 每个字段各合各的，后改的留下；文字按字合（words.rs）。删除不真删，只记下「删的时候见过哪些改动」：
//! 有它没见过的改动，这样东西就还在。所以「一边擦掉、一边挪动」留下挪过的，「知道删了以后」不会复活。

use std::cmp::Ordering;
use std::sync::Arc;

use base64::{engine::general_purpose::STANDARD, Engine};
use serde::ser::{SerializeMap, SerializeSeq};
use serde::{Serialize, Serializer};
use serde_json::Value;

use crate::clock::{Dots, Num, Reg, Stamp};
use crate::pages::Layout;
use crate::points;
use crate::things::{self, DraftThing, Thing};
use crate::words::{self, fingerprint, Words};

pub const TOOLS: [&str; 3] = ["pen", "marker", "highlighter"];
pub const TEXT: &str = "text";
const MAX_POINTS: usize = 20_000;
/// 页面里打到 20000 个字为止，几台合起来可以更长：不能为了上限丢字（docs/protocol.zh-CN.md「合并文字框」）
const MAX_TEXT: usize = 200_000;
const MAX_MASK_SEGMENTS: usize = 1024;
const INK: Color = *b"#1b1b1f";

pub type Color = [u8; 7];
/// 橡皮啃掉的几条链 `[半径, x0, y0, x1, y1, ...]`
pub type Chains = Vec<Vec<Num>>;

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Shape {
    /// 在哪一页（pages.rs），点是页内的位置；不是文档板的是空的
    pub page: Box<str>,
    /// 编码后的点列（points.rs）
    pub points: Arc<[u8]>,
    /// 缩放时和点一起变，所以不单独合
    pub width: Num,
    pub cut: u8,
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Mask {
    /// 照着哪一次的形状擦的。笔迹被另一台挪走之后，擦的位置就不对了，不能照原样套上去：
    /// 那会擦掉没人擦过的墨。
    pub on: Stamp,
    pub chains: Chains,
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Breaks {
    /// 排版时的字、宽度、字号、粗体。对不上就不给，由页面重排
    pub of: u64,
    pub at: Vec<u32>,
}

#[derive(Clone, Debug)]
pub struct Ink {
    pub tool: Reg<u8>,
    pub shape: Reg<Shape>,
    pub mask: Option<Box<Reg<Mask>>>,
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Corner {
    pub page: Box<str>,
    pub x: i64,
    pub y: i64,
}

/// 插入的一页空白，放上来以后不变。
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct PageBody {
    /// 接在哪一页后面，见 pages.rs
    pub after: Box<str>,
    pub width: Num,
    pub height: Num,
}

#[derive(Clone, Debug)]
pub struct TextBox {
    /// 左上角和大小分开合：打字会让框变大，另一台同时在挪它，两样都要留下。单位 1/8
    pub corner: Reg<Corner>,
    pub size: Reg<(i64, i64)>,
    pub font: Reg<Num>,
    /// 行距，没有就按字号
    pub spacing: Reg<Option<Num>>,
    pub auto: Reg<bool>,
    pub breaks: Reg<Breaks>,
    pub words: Words,
}

#[derive(Clone, Debug)]
pub enum Body {
    Ink(Ink),
    Text(Box<TextBox>),
    /// 图片，和以后的版本才有的种类
    Thing(Box<Thing>),
    Page(Reg<PageBody>),
}

/// 分组和锁定。只有 `tag` 操作改它们：`update` 里带来的不算，撤销删除也不会带回旧的。
#[derive(Clone, Debug, PartialEq, Default)]
pub struct Marks {
    pub group: Option<Box<str>>,
    pub lock: bool,
}

/// `tag` 操作里的一项，没给的不改。
#[derive(Clone, Debug, PartialEq)]
pub struct Tag {
    pub id: Box<str>,
    group: Option<Option<Box<str>>>,
    lock: Option<bool>,
}

#[derive(Clone, Debug)]
pub struct Item {
    pub id: Box<str>,
    /// 每个号最后一次动它（改或删）。据此算出别人缺哪些
    pub log: Dots,
    /// 每个号最后一次改它
    pub edits: Dots,
    /// 删除的人见过的改动
    pub seen: Dots,
    pub n: Reg<i64>,
    pub dev: Reg<Box<str>>,
    pub color: Reg<Color>,
    pub group: Reg<Option<Box<str>>>,
    pub lock: Reg<bool>,
    pub body: Body,
}

/// 校验过的一笔，还没盖章。
#[derive(Clone, Debug, PartialEq)]
pub struct Draft {
    pub id: Box<str>,
    pub n: Option<i64>,
    dev: Box<str>,
    color: Color,
    /// 新放上来的和整块换掉的才看
    pub marks: Marks,
    body: DraftBody,
}

#[derive(Clone, Debug, PartialEq)]
enum DraftBody {
    Ink { tool: u8, shape: Shape, chains: Chains },
    Text(Box<DraftText>),
    Thing(Box<DraftThing>),
}

#[derive(Clone, Debug, PartialEq)]
struct DraftText {
    corner: Corner,
    size: (i64, i64),
    font: Num,
    spacing: Option<Num>,
    auto: bool,
    breaks: Vec<u32>,
    plain: String,
    bold: Vec<u32>,
}

pub fn is_id(value: &str) -> bool {
    (1..=64).contains(&value.len()) && value.bytes().all(|c| c.is_ascii_alphanumeric() || b"_.:-".contains(&c))
}

fn group(raw: &Value) -> Option<Box<str>> {
    raw.as_str().filter(|id| is_id(id)).map(Box::from)
}

fn lock(raw: &Value) -> bool {
    raw.as_f64() == Some(1.0) || raw.as_bool() == Some(true)
}

impl Tag {
    /// `{"id", "grp"?, "lock"?}`，null 是去掉。有一项不合法时返回 None。
    pub fn parse(raw: &Value) -> Option<Tag> {
        let id = raw.get("id")?.as_str().filter(|id| is_id(id))?.into();
        let group = match raw.get("grp") {
            Some(Value::Null) => Some(None),
            Some(raw) => Some(Some(group(raw)?)),
            None => None,
        };
        let lock = match raw.get("lock") {
            Some(Value::Null) => Some(false),
            Some(raw) => Some(lock(raw).then_some(true)?),
            None => None,
        };
        Some(Tag { id, group, lock })
    }

    /// 把 `item` 现在的说出来。
    pub fn of(item: &Item) -> Tag {
        Tag { id: item.id.clone(), group: Some(item.group.value.clone()), lock: Some(item.lock.value) }
    }
}

impl Serialize for Tag {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        let mut map = to.serialize_map(None)?;
        map.serialize_entry("id", &*self.id)?;
        if let Some(group) = &self.group {
            map.serialize_entry("grp", group)?;
        }
        if let Some(lock) = self.lock {
            map.serialize_entry("lock", &lock.then_some(1))?;
        }
        map.end()
    }
}

fn color(raw: Option<&Value>) -> Color {
    raw.and_then(Value::as_str).and_then(parse_color).unwrap_or(INK)
}

pub fn parse_color(text: &str) -> Option<Color> {
    let bytes: Color = text.as_bytes().try_into().ok()?;
    (bytes[0] == b'#' && bytes[1..].iter().all(u8::is_ascii_hexdigit)).then_some(bytes)
}

/// 遮罩。有不合法的链、或者超出了上限时：`lenient` 只丢那几条，否则整个不收（`None`）。
pub fn mask(raw: Option<&Value>, lenient: bool) -> Option<Chains> {
    let Some(raw) = raw.filter(|raw| !raw.is_null()) else { return Some(Vec::new()) };
    let mut segments = 0;
    let chains = raw.as_array()?.iter().map(|chain| {
        let chain = chain.as_array()?;
        let values = chain.iter().map(|one| one.as_f64().map(Num)).collect::<Option<Vec<Num>>>()?;
        segments += values.len().saturating_sub(3) / 2;
        let near = values.iter().all(|one| one.0.abs() <= points::LIMIT);
        (values.len() >= 5 && values.len() % 2 == 1 && values[0].0 > 0.0 && near && segments <= MAX_MASK_SEGMENTS)
            .then_some(values)
    });
    if lenient {
        Some(chains.flatten().collect())
    } else {
        chains.collect()
    }
}

/// 字里的位置列表。规则同 models._offsets，长度按 UTF-16 算（字段本来就是 UTF-16 位置）。
fn offsets(raw: Option<&Value>, length: usize, pairs: bool) -> Vec<u32> {
    let read = || {
        let values = raw?.as_array()?.iter().map(|one| one.as_u64().map(|v| v as u32)).collect::<Option<Vec<_>>>()?;
        let inside = values.iter().all(|&one| one as usize <= length);
        let good = if pairs {
            // 相邻两段可以首尾相接，每一段自己不能是空的
            values.len() % 2 == 0
                && values.chunks_exact(2).all(|one| one[0] < one[1])
                && values.windows(2).all(|two| two[0] <= two[1])
        } else {
            values.windows(2).all(|two| two[0] < two[1])
                && values.first().is_some_and(|&one| one > 0)
                && values.last().is_some_and(|&one| (one as usize) < length)
        };
        (inside && good).then_some(values)
    };
    read().unwrap_or_default()
}

/// 粗体只留一种写法：首尾相接的并成一段；落在一个字中间的位置（表情占两个）算在这个字前面，和页面画的一样。
/// 照原样交给合并库会把这个字切成两半，变成「�」。
fn tidy(plain: &str, ranges: Vec<u32>) -> Vec<u32> {
    let mut whole = Vec::with_capacity(ranges.len());
    let (mut chars, mut start, mut end) = (plain.chars(), 0, 0);
    for place in ranges {
        while end <= place {
            let Some(one) = chars.next() else {
                start = end;
                break;
            };
            (start, end) = (end, end + one.len_utf16() as u32);
        }
        whole.push(start);
    }
    let mut out: Vec<u32> = Vec::with_capacity(whole.len());
    for range in whole.chunks_exact(2).filter(|one| one[0] < one[1]) {
        match out.last_mut() {
            Some(last) if *last == range[0] => *last = range[1],
            _ => out.extend(range),
        }
    }
    out
}

impl Draft {
    /// 校验一笔，规则同 models.sanitize_stroke：颜色、笔宽坏了换成默认值，点坏了整笔不收。
    /// `lenient`：读旧文件时用，点列可以是 base64，遮罩坏了只丢遮罩。
    pub fn parse(raw: &Value, lenient: bool) -> Option<Draft> {
        let id = raw.get("id")?.as_str().filter(|id| is_id(id))?.into();
        let n = raw.get("n").and_then(Value::as_i64).filter(|n| (0..1 << 40).contains(n));
        let dev = raw.get("dev").and_then(Value::as_str).unwrap_or_default().chars().take(16).collect::<String>();
        let tool = raw.get("tool").and_then(Value::as_str).unwrap_or("pen");
        let encoded: Arc<[u8]> = match raw.get("p")? {
            Value::String(packed) if lenient => {
                let flat = points::decode(&STANDARD.decode(packed).ok()?)?;
                (flat.len() <= MAX_POINTS * 3).then(|| points::encode(&flat))??.into()
            }
            Value::Array(flat) if flat.len() <= MAX_POINTS * 3 => {
                points::encode(&flat.iter().map(Value::as_f64).collect::<Option<Vec<f64>>>()?)?.into()
            }
            _ => return None,
        };
        let body = if tool == TEXT {
            Self::text(raw, &encoded)?
        } else if let Some(thing) = DraftThing::parse(raw, &encoded, lenient) {
            DraftBody::Thing(Box::new(thing?))
        } else {
            let width = raw.get("w").and_then(Value::as_f64).unwrap_or(3.0).clamp(0.5, 96.0);
            let cut = raw.get("cut").and_then(Value::as_u64).filter(|cut| (1..=3).contains(cut)).unwrap_or(0) as u8;
            let chains = match mask(raw.get("m"), lenient) {
                None if lenient => Vec::new(), // 整个 m 都不是列表
                chains => chains?,
            };
            let tool = TOOLS.iter().position(|one| *one == tool).unwrap_or(0) as u8;
            DraftBody::Ink { tool, shape: Shape { page: "".into(), points: encoded, width: Num(width), cut }, chains }
        };
        let marks = Marks { group: raw.get("grp").and_then(group), lock: raw.get("lock").is_some_and(lock) };
        Some(Draft { id, n, dev: dev.into(), color: color(raw.get("color")), marks, body })
    }

    fn text(raw: &Value, encoded: &[u8]) -> Option<DraftBody> {
        let p = points::decode(encoded).filter(|p| p.len() == 6)?;
        let (left, top) = (p[0].min(p[3]), p[1].min(p[4]));
        let (right, bottom) = (p[0].max(p[3]).max(left + 1.0), p[1].max(p[4]).max(top + 1.0));
        let units = |value: f64| (value * points::QUANT) as i64;
        let plain = match raw.get("x") {
            None => String::new(),
            Some(words) => words.as_str()?.replace("\r\n", "\n").replace('\r', "\n"),
        };
        if plain.chars().count() > MAX_TEXT {
            return None;
        }
        let length = plain.encode_utf16().count();
        let auto = matches!(raw.get("aw"), Some(aw) if aw.as_u64() == Some(1) || aw.as_bool() == Some(true));
        Some(DraftBody::Text(Box::new(DraftText {
            corner: Corner { page: "".into(), x: units(left), y: units(top) },
            size: (units(right - left), units(bottom - top)),
            font: Num(raw.get("fs").and_then(Value::as_f64).unwrap_or(18.0).clamp(1.0, 4000.0)),
            spacing: raw.get("lh").and_then(Value::as_f64).filter(|one| (1.0..=20_000.0).contains(one)).map(Num),
            auto,
            breaks: if auto { Vec::new() } else { offsets(raw.get("br"), length, false) },
            bold: tidy(&plain, offsets(raw.get("b"), length, true)),
            plain,
        })))
    }
}

impl Draft {
    /// 不看分组和锁定：别人分了组，不算改过这一笔。
    pub fn unmarked(mut self) -> Draft {
        self.marks = Marks::default();
        self.n = None;
        self
    }

    /// 网页改的时候看到的是 `before`，现在已经是 `now`：只把它真的改了的那几样放到现在的上面。
    /// 种类对不上返回 None。
    pub fn rebase(self, before: &Draft, now: &Draft) -> Option<Draft> {
        fn pick<T: PartialEq + Clone>(new: T, before: &T, now: &T) -> T {
            if new == *before {
                now.clone()
            } else {
                new
            }
        }
        let body = match (self.body, &before.body, &now.body) {
            (
                DraftBody::Ink { tool, shape, chains },
                DraftBody::Ink { tool: old_tool, shape: old_shape, chains: old_chains },
                DraftBody::Ink { tool: now_tool, shape: now_shape, chains: now_chains },
            ) => {
                // 照旧的形状擦的，挪过以后就不对了：留挪过的
                let stale = shape == *old_shape && (chains == *old_chains || old_shape != now_shape);
                DraftBody::Ink {
                    tool: pick(tool, old_tool, now_tool),
                    shape: pick(shape, old_shape, now_shape),
                    chains: if stale { now_chains.clone() } else { chains },
                }
            }
            (DraftBody::Text(new), DraftBody::Text(old), DraftBody::Text(now)) => {
                let (plain, bold) =
                    words::merge((&old.plain, &old.bold), (&now.plain, &now.bold), (&new.plain, &new.bold))?;
                let mut out = Box::new(DraftText {
                    corner: pick(new.corner.clone(), &old.corner, &now.corner),
                    size: pick(new.size, &old.size, &now.size),
                    font: pick(new.font, &old.font, &now.font),
                    spacing: pick(new.spacing, &old.spacing, &now.spacing),
                    auto: pick(new.auto, &old.auto, &now.auto),
                    breaks: Vec::new(),
                    plain,
                    bold,
                });
                // 换行是照整个框排的：和哪一份一样就用哪一份的，都不一样由页面重排
                let laid = |one: &DraftText| {
                    (one.size, one.font, one.auto, &one.plain, &one.bold)
                        == (out.size, out.font, out.auto, &out.plain, &out.bold)
                };
                let breaks = [&*new, &**now].into_iter().find(|one| laid(one)).map(|one| one.breaks.clone());
                out.breaks = breaks.unwrap_or_default();
                DraftBody::Text(out)
            }
            (DraftBody::Thing(new), DraftBody::Thing(old), DraftBody::Thing(now)) => {
                DraftBody::Thing(Box::new(DraftThing {
                    corner: pick(new.corner, &old.corner, &now.corner),
                    rest: pick(new.rest, &old.rest, &now.rest),
                }))
            }
            _ => return None,
        };
        Some(Draft {
            id: self.id,
            n: self.n,
            dev: pick(self.dev, &before.dev, &now.dev),
            color: pick(self.color, &before.color, &now.color),
            marks: self.marks,
            body,
        })
    }
}

/// 橡皮的位置挪 `(dx, dy)`（单位 1/8）。取三位小数，来回挪不走样。
pub fn slide(chains: &mut Chains, (dx, dy): (i64, i64)) {
    for chain in chains.iter_mut().filter(|_| (dx, dy) != (0, 0)) {
        for (index, one) in chain.iter_mut().enumerate().skip(1) {
            let by = if index % 2 == 1 { dx } else { dy };
            one.0 = ((one.0 + by as f64 / points::QUANT) * 1000.0).round() / 1000.0;
        }
    }
}

impl Draft {
    fn page(&self) -> &str {
        match &self.body {
            DraftBody::Ink { shape, .. } => &shape.page,
            DraftBody::Text(text) => &text.corner.page,
            DraftBody::Thing(thing) => &thing.corner.page,
        }
    }

    /// 上下的正中，单位 1/8。
    pub(crate) fn middle(&self) -> f64 {
        match &self.body {
            DraftBody::Ink { shape, .. } => points::middle(&shape.points),
            DraftBody::Text(text) => text.corner.y as f64 + text.size.1 as f64 / 2.0,
            DraftBody::Thing(thing) => thing.middle(),
        }
    }

    /// 整块的坐标换成 `page` 里的。
    fn onto(mut self, page: &str, (x, y): (i64, i64)) -> Option<Draft> {
        match &mut self.body {
            DraftBody::Ink { shape, chains, .. } => {
                shape.page = page.into();
                shape.points = points::shifted(&shape.points, (-x, -y))?.into();
                slide(chains, (-x, -y));
            }
            DraftBody::Text(text) => {
                text.corner = Corner { page: page.into(), x: text.corner.x - x, y: text.corner.y - y };
            }
            DraftBody::Thing(thing) => **thing = thing.as_ref().clone().onto(page, (x, y)),
        }
        Some(self)
    }

    fn same_spot(&self, other: &Draft) -> bool {
        match (&self.body, &other.body) {
            (DraftBody::Ink { shape: a, .. }, DraftBody::Ink { shape: b, .. }) => a == b,
            (DraftBody::Text(a), DraftBody::Text(b)) => a.corner == b.corner,
            (DraftBody::Thing(a), DraftBody::Thing(b)) => a.corner == b.corner,
            _ => false,
        }
    }

    /// 归到页上。和 `like` 在同一个地方的留在它那一页，不然没挪过的也会变成挪过。
    pub fn placed(self, layout: Option<&Layout>, like: Option<&Draft>) -> Option<Draft> {
        let Some(layout) = layout else { return Some(self) };
        // 那一页不在这份版面上：写的人看到的它在别处，位置一样只是凑巧
        if let Some(like) = like.filter(|like| layout.has(like.page())) {
            let kept = self.clone().onto(like.page(), layout.shift(like.page()))?;
            if kept.same_spot(like) {
                return Some(kept);
            }
        }
        let page = layout.nearest(self.middle());
        self.onto(page, layout.shift(page))
    }
}

impl TextBox {
    fn layout(&self) -> u64 {
        let numbers = [self.size.value.0 as u64, self.font.value.0.to_bits()];
        let bold = self.words.bold.iter().flat_map(|one| one.to_le_bytes());
        fingerprint(
            self.words.plain.bytes().chain([0xff]).chain(bold).chain(numbers.into_iter().flat_map(u64::to_le_bytes)),
        )
    }

    pub fn breaks(&self) -> &[u32] {
        if self.auto.value || self.breaks.value.of != self.layout() {
            &[]
        } else {
            &self.breaks.value.at
        }
    }
}

impl Ink {
    /// 照现在这个形状擦的那些。
    pub fn chains(&self) -> &[Vec<Num>] {
        self.mask.as_ref().filter(|mask| mask.value.on == self.shape.at).map_or(&[], |mask| &mask.value.chains)
    }

    fn set_mask(&mut self, at: Stamp, chains: Chains) -> bool {
        if self.chains() == chains {
            return false;
        }
        self.mask = Some(Box::new(Reg::new(at, Mask { on: self.shape.at, chains })));
        true
    }
}

impl Item {
    pub fn new(draft: Draft, n: i64, at: Stamp) -> Option<Item> {
        let body = match draft.body {
            DraftBody::Ink { tool, shape, chains } => {
                let mut ink = Ink { tool: Reg::new(at, tool), shape: Reg::new(at, shape), mask: None };
                ink.set_mask(at, chains);
                Body::Ink(ink)
            }
            DraftBody::Text(draft_text) => {
                let DraftText { corner, size, font, spacing, auto, breaks, plain, bold } = *draft_text;
                let mut text = TextBox {
                    corner: Reg::new(at, corner),
                    size: Reg::new(at, size),
                    font: Reg::new(at, font),
                    spacing: Reg::new(at, spacing),
                    auto: Reg::new(at, auto),
                    breaks: Reg::new(at, Breaks { of: 0, at: breaks }),
                    words: Words::new(&draft.id, &plain, &bold, at)?,
                };
                text.breaks.value.of = text.layout();
                Body::Text(Box::new(text))
            }
            DraftBody::Thing(thing) => {
                Body::Thing(Box::new(Thing { corner: Reg::new(at, thing.corner), rest: Reg::new(at, thing.rest) }))
            }
        };
        let touched = Dots::of(at);
        Some(Item {
            id: draft.id,
            log: touched.clone(),
            edits: touched,
            seen: Dots::default(),
            n: Reg::new(at, n),
            dev: Reg::new(at, draft.dev),
            color: Reg::new(at, draft.color),
            group: Reg::new(at, draft.marks.group),
            lock: Reg::new(at, draft.marks.lock),
            body,
        })
    }

    /// 插入的一页。
    pub fn page(id: &str, body: PageBody, at: Stamp) -> Item {
        let touched = Dots::of(at);
        Item {
            id: id.into(),
            log: touched.clone(),
            edits: touched,
            seen: Dots::default(),
            n: Reg::new(at, 0),
            dev: Reg::new(at, "".into()),
            color: Reg::new(at, INK),
            group: Reg::new(at, None),
            lock: Reg::new(at, false),
            body: Body::Page(Reg::new(at, body)),
        }
    }

    pub fn is_page(&self) -> bool {
        matches!(self.body, Body::Page(_))
    }

    /// 在哪一页上。
    pub fn on(&self) -> &str {
        match &self.body {
            Body::Ink(ink) => &ink.shape.value.page,
            Body::Text(text) => &text.corner.value.page,
            Body::Thing(thing) => &thing.corner.value.page,
            Body::Page(_) => "",
        }
    }

    /// 删掉一页：连它上面 `known` 这些改动都见过。
    pub fn remove_page(&mut self, at: Stamp, known: &Dots) {
        self.seen.join(known);
        self.remove(at);
    }

    pub fn alive(&self) -> bool {
        !self.seen.covers(&self.edits)
    }

    fn touch(&mut self, at: Stamp) {
        self.log.raise(at);
        self.edits.raise(at);
    }

    /// 现在的样子，不带分组和锁定，位置是页内的。页没有。
    pub fn draft(&self) -> Option<Draft> {
        let body = match &self.body {
            Body::Ink(ink) => {
                DraftBody::Ink { tool: ink.tool.value, shape: ink.shape.value.clone(), chains: ink.chains().to_vec() }
            }
            Body::Text(text) => DraftBody::Text(Box::new(DraftText {
                corner: text.corner.value.clone(),
                size: text.size.value,
                font: text.font.value,
                spacing: text.spacing.value,
                auto: text.auto.value,
                breaks: text.breaks().to_vec(),
                plain: text.words.plain.to_string(),
                bold: text.words.bold.to_vec(),
            })),
            Body::Thing(thing) => DraftBody::Thing(Box::new(DraftThing {
                corner: thing.corner.value.clone(),
                rest: thing.rest.value.clone(),
            })),
            Body::Page(_) => return None,
        };
        let (dev, color) = (self.dev.value.clone(), self.color.value);
        Some(Draft { id: self.id.clone(), n: None, dev, color, marks: Marks::default(), body })
    }

    pub fn same_kind(&self, draft: &Draft) -> bool {
        matches!(
            (&self.body, &draft.body),
            (Body::Ink(_), DraftBody::Ink { .. })
                | (Body::Text(_), DraftBody::Text { .. })
                | (Body::Thing(_), DraftBody::Thing(_))
        )
    }

    /// 换成 `draft` 的样子，只有不一样的字段算改动。返回 None 表示做不到（种类不同、文字库出错）。
    pub fn update(&mut self, draft: Draft, at: Stamp) -> Option<bool> {
        let mut changed = self.color.set(at, draft.color) | self.dev.set(at, draft.dev);
        match (&mut self.body, draft.body) {
            (Body::Ink(ink), DraftBody::Ink { tool, shape, chains }) => {
                changed |= ink.tool.set(at, tool) | ink.shape.set(at, shape);
                changed |= ink.set_mask(at, chains);
            }
            (Body::Text(text), DraftBody::Text(new)) => {
                let DraftText { corner, size, font, spacing, auto, breaks, plain, bold } = *new;
                changed |= text.corner.set(at, corner) | text.size.set(at, size);
                changed |= text.font.set(at, font) | text.spacing.set(at, spacing) | text.auto.set(at, auto);
                if let Some(words) = text.words.update(at, &plain, &bold)? {
                    text.words = words;
                    changed = true;
                }
                if text.breaks() != breaks {
                    text.breaks = Reg::new(at, Breaks { of: text.layout(), at: breaks });
                    changed = true;
                }
            }
            (Body::Thing(thing), DraftBody::Thing(new)) => {
                changed |= thing.corner.set(at, new.corner) | thing.rest.set(at, new.rest);
            }
            _ => return None,
        }
        if changed {
            self.touch(at);
        }
        Some(changed)
    }

    /// 换成 `draft`，但是文字框里 `draft` 少了的字都留着：它不是接着这一份改的，少了不等于删了。
    /// `words_only`：别的也都留着，只把它多的字加进来。
    pub fn update_keeping_words(&mut self, mut draft: Draft, at: Stamp, words_only: bool) -> Option<()> {
        let mut more = Vec::new();
        if let (Body::Text(own), DraftBody::Text(new)) = (&self.body, &mut draft.body) {
            let theirs = std::mem::replace(&mut new.plain, own.words.plain.to_string());
            if new.plain != theirs {
                more = words::added(&own.words.plain, &theirs).into_iter().map(|(at, one)| (at, one.into())).collect();
                (new.bold, new.breaks) = (own.words.bold.to_vec(), Vec::new());
            }
        }
        if !words_only {
            self.update(draft, at)?;
        }
        for (place, insert) in more {
            let insert: String = insert;
            self.splice(at, place, 0, &insert)?;
        }
        Some(())
    }

    pub fn splice(&mut self, at: Stamp, place: usize, delete: usize, insert: &str) -> Option<bool> {
        let Body::Text(text) = &mut self.body else { return None };
        if delete == 0 && insert.is_empty() {
            return Some(false);
        }
        text.words = text.words.splice(at, place, delete, insert)?;
        self.touch(at);
        Some(true)
    }

    pub fn set_mask(&mut self, at: Stamp, chains: Chains) -> bool {
        let Body::Ink(ink) = &mut self.body else { return false };
        let changed = ink.set_mask(at, chains);
        if changed {
            self.touch(at);
        }
        changed
    }

    pub fn tag(&mut self, at: Stamp, tag: Tag) -> bool {
        let group = tag.group.is_some_and(|group| self.group.set(at, group));
        let changed = tag.lock.is_some_and(|lock| self.lock.set(at, lock)) | group;
        if changed {
            self.touch(at);
        }
        changed
    }

    pub fn mark(&mut self, at: Stamp, marks: Marks) {
        self.tag(at, Tag { id: self.id.clone(), group: Some(marks.group), lock: Some(marks.lock) });
    }

    pub fn set_order(&mut self, at: Stamp, n: i64) {
        if self.n.set(at, n) {
            self.touch(at);
        }
    }

    pub fn remove(&mut self, at: Stamp) {
        self.seen.join(&self.edits.clone());
        self.log.raise(at);
    }

    /// 撤销删除：算一次新的改动。
    pub fn revive(&mut self, at: Stamp) {
        self.touch(at);
    }

    /// 合进另一台的同一样东西。返回有没有变。
    pub fn join(&mut self, other: &Item) -> Result<bool, String> {
        let mut changed = match (&mut self.body, &other.body) {
            (Body::Ink(mine), Body::Ink(theirs)) => {
                let mask = match (&mut mine.mask, &theirs.mask) {
                    // 先看照着哪次形状擦的：照旧形状擦的再晚，也不能顶掉照新形状擦的
                    (Some(mine), Some(theirs))
                        if (theirs.value.on, theirs.at, &theirs.value.chains)
                            > (mine.value.on, mine.at, &mine.value.chains) =>
                    {
                        *mine = theirs.clone();
                        true
                    }
                    (mine @ None, Some(theirs)) => {
                        *mine = Some(theirs.clone());
                        true
                    }
                    _ => false,
                };
                mask | mine.tool.join(&theirs.tool) | mine.shape.join(&theirs.shape)
            }
            (Body::Text(mine), Body::Text(theirs)) => {
                let words = match mine.words.join(&theirs.words)? {
                    Some(words) => {
                        mine.words = words;
                        true
                    }
                    None => false,
                };
                words
                    | mine.corner.join(&theirs.corner)
                    | mine.size.join(&theirs.size)
                    | mine.font.join(&theirs.font)
                    | mine.spacing.join(&theirs.spacing)
                    | mine.auto.join(&theirs.auto)
                    | mine.breaks.join(&theirs.breaks)
            }
            (Body::Thing(mine), Body::Thing(theirs)) => mine.corner.join(&theirs.corner) | mine.rest.join(&theirs.rest),
            (Body::Page(mine), Body::Page(theirs)) => mine.join(theirs),
            // id 是随机的，撞上只可能是坏数据。总得选一个，两边选得一样
            (mine, theirs) => {
                let rank = |body: &Body| match body {
                    Body::Ink(_) => 0,
                    Body::Text(_) => 1,
                    Body::Thing(_) => 2,
                    Body::Page(_) => 3,
                };
                let taken = rank(theirs) > rank(mine);
                if taken {
                    *mine = theirs.clone();
                }
                taken
            }
        };
        changed |= self.group.join(&other.group) | self.lock.join(&other.lock);
        changed |= self.n.join(&other.n) | self.dev.join(&other.dev) | self.color.join(&other.color);
        changed |= self.log.join(&other.log) | self.edits.join(&other.edits) | self.seen.join(&other.seen);
        Ok(changed)
    }

    /// 从下往上的顺序。两台离线时发出的序号会相同，这时按 id 排，每台都一样。
    pub fn order(&self, other: &Item) -> Ordering {
        (self.n.value, &self.id).cmp(&(other.n.value, &other.id))
    }
}

/// 线上和快照里的样子（`p` 是数组），第二项是它那一页的位置。直接写出去，不经过 `Value`：五万笔的点变成
/// `Value` 要几百 MB。由 [`crate::board::Board::wire`] 给出。
pub struct Wire<'a>(pub &'a Item, pub (i64, i64));
/// `.wbz` 里的样子（`p` 是 base64），字段和顺序同 storage.encode。
pub struct Filed<'a>(pub &'a Item, pub (i64, i64));

struct Flat<'a>(&'a [u8]);

impl Serialize for Flat<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        let flat = points::decode(self.0).ok_or_else(|| serde::ser::Error::custom("点列坏了"))?;
        let mut seq = to.serialize_seq(Some(flat.len()))?;
        flat.iter().try_for_each(|one| seq.serialize_element(one))?;
        seq.end()
    }
}

struct Numbers<'a>(&'a [Vec<Num>]);

impl Serialize for Numbers<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        to.collect_seq(self.0.iter().map(|chain| chain.iter().map(|one| one.0).collect::<Vec<f64>>()))
    }
}

fn show<M: SerializeMap>(item: &Item, shift: (i64, i64), map: &mut M, filed: bool) -> Result<(), M::Error> {
    let text = |bytes: &[u8]| String::from_utf8_lossy(bytes).into_owned();
    map.serialize_entry("id", &*item.id)?;
    map.serialize_entry("color", &text(&item.color.value))?;
    map.serialize_entry("n", &item.n.value)?;
    map.serialize_entry("dev", &*item.dev.value)?;
    if let Some(group) = &item.group.value {
        map.serialize_entry("grp", group)?;
    }
    if item.lock.value {
        map.serialize_entry("lock", &1)?;
    }
    let points = |map: &mut M, bytes: &[u8]| match filed {
        true => map.serialize_entry("p", &STANDARD.encode(bytes)),
        false => map.serialize_entry("p", &Flat(bytes)),
    };
    match &item.body {
        Body::Ink(ink) => {
            map.serialize_entry("tool", TOOLS[usize::from(ink.tool.value).min(2)])?;
            map.serialize_entry("w", &ink.shape.value.width.0)?;
            let moved = points::shifted(&ink.shape.value.points, shift);
            points(map, &moved.ok_or_else(|| serde::ser::Error::custom("点列坏了"))?)?;
            if ink.shape.value.cut > 0 {
                map.serialize_entry("cut", &ink.shape.value.cut)?;
            }
            if !ink.chains().is_empty() {
                let mut chains = ink.chains().to_vec();
                slide(&mut chains, shift);
                map.serialize_entry("m", &Numbers(&chains))?;
            }
        }
        Body::Text(text) => {
            map.serialize_entry("tool", TEXT)?;
            map.serialize_entry("w", &1.0)?;
            let (corner, size) = (&text.corner.value, text.size.value);
            let corner = (corner.x + shift.0, corner.y + shift.1);
            let unit = |value: i64| value as f64 / points::QUANT;
            let flat = [unit(corner.0), unit(corner.1), 0.0, unit(corner.0 + size.0), unit(corner.1 + size.1), 0.0];
            points(map, &points::encode(&flat).ok_or_else(|| serde::ser::Error::custom("框的位置坏了"))?)?;
            map.serialize_entry("x", &*text.words.plain)?;
            map.serialize_entry("fs", &text.font.value.0)?;
            if let Some(spacing) = text.spacing.value {
                map.serialize_entry("lh", &spacing.0)?;
            }
            if !text.words.bold.is_empty() {
                map.serialize_entry("b", &*text.words.bold)?;
            }
            if text.auto.value {
                map.serialize_entry("aw", &1)?;
            } else if !text.breaks().is_empty() {
                map.serialize_entry("br", text.breaks())?;
            }
        }
        Body::Thing(thing) => {
            let rest = &thing.rest.value;
            map.serialize_entry("tool", &rest.tool)?;
            map.serialize_entry("w", &rest.width.0)?;
            let moved = things::placed(thing, shift);
            points(map, &moved.ok_or_else(|| serde::ser::Error::custom("点列坏了"))?)?;
            let own: serde_json::Map<String, Value> =
                serde_json::from_str(&things::slid(&rest.own, shift)).map_err(serde::ser::Error::custom)?;
            own.iter().try_for_each(|(key, value)| map.serialize_entry(key, value))?;
        }
        Body::Page(_) => {}
    }
    Ok(())
}

impl Serialize for Wire<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        let mut map = to.serialize_map(None)?;
        show(self.0, self.1, &mut map, false)?;
        map.end()
    }
}

impl Serialize for Filed<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        let mut map = to.serialize_map(None)?;
        show(self.0, self.1, &mut map, true)?;
        map.end()
    }
}
