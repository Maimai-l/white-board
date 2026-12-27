//! 图片，和以后的版本才有的种类：自己的字段原样留着，写成 JSON，不拆开合。
//!
//! 内核只管它在哪里、有没有删。图片的字段要互相对得上（外框的长宽比和裁剪以后的原图一样），不认识的种类不知道
//! 哪几项有关系，所以除了位置，别的当成一个字段：两台各改一样时留后改的那一整份。校验规则同
//! whiteboard/pictures.py 和 models.sanitize_unknown。

use std::borrow::Cow;
use std::sync::Arc;

use serde_json::{json, Map, Value};

use crate::clock::{Num, Reg};
use crate::item::{is_id, mask, slide, Corner, TEXT, TOOLS};
use crate::points;

pub const PICTURE: &str = "image";
const BASIC: [&str; 7] = ["id", "tool", "color", "w", "p", "dev", "n"];
const MARKS: [&str; 2] = ["grp", "lock"];
/// 自己的字段最多套这么多层、收到的写成 JSON 最多这么多字节
const MAX_DEPTH: usize = 32;
const MAX_OWN: usize = 5_000_000;
/// 图片：每边、一共最多多少像素；外框每边至少多大，长宽比允许差多少（白板坐标）
const MAX_SIDE: u64 = 50_000;
const MAX_PIXELS: u64 = 120_000_000;
const MIN_SHOWN: f64 = 0.5;
const SLACK: f64 = 0.5;

/// 位置以外的全部。
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Rest {
    pub tool: Box<str>,
    /// 从第一个点数起
    pub points: Arc<[u8]>,
    pub width: Num,
    /// 自己的字段，一个 JSON 对象
    pub own: Arc<str>,
}

#[derive(Clone, Debug)]
pub struct Thing {
    /// 第一个点
    pub corner: Reg<Corner>,
    pub rest: Reg<Rest>,
}

/// 校验过的，还没盖章。
#[derive(Clone, Debug, PartialEq)]
pub struct DraftThing {
    pub corner: Corner,
    pub rest: Rest,
}

fn own_fields(raw: &Value) -> Map<String, Value> {
    // 下划线开头的名字留给页面记自己算出来的东西
    let kept = |key: &str| !BASIC.contains(&key) && !MARKS.contains(&key) && !key.starts_with('_');
    let fields = raw.as_object().into_iter().flatten();
    fields.filter(|(key, _)| kept(key)).map(|(key, value)| (key.clone(), value.clone())).collect()
}

fn unregistered(raw: &Value) -> Option<&str> {
    let tool = raw.get("tool")?.as_str()?;
    (!TOOLS.contains(&tool) && tool != TEXT && tool != PICTURE).then_some(tool)
}

/// 笔迹没有的字段，一个也没有的只是写错了的 `tool`。
fn has_own(own: &Map<String, Value>) -> bool {
    own.keys().any(|key| key != "m" && key != "cut")
}

fn deeper_than(value: &Value, left: usize) -> bool {
    match value {
        Value::Array(all) => left == 0 || all.iter().any(|one| deeper_than(one, left - 1)),
        Value::Object(all) => left == 0 || all.values().any(|one| deeper_than(one, left - 1)),
        _ => false,
    }
}

impl DraftThing {
    /// 外层 None：这不是图片，也不是不认识的种类。里层 None：不合法。
    pub fn parse(raw: &Value, encoded: &[u8], lenient: bool) -> Option<Option<DraftThing>> {
        if raw.get("tool").and_then(Value::as_str) == Some(PICTURE) {
            return Some(Self::picture(raw, encoded));
        }
        let own = own_fields(raw);
        let tool = unregistered(raw).filter(|tool| is_id(tool) && has_own(&own))?;
        let width = raw.get("w").and_then(Value::as_f64).unwrap_or(3.0);
        let own = Value::Object(own);
        if deeper_than(&own, MAX_DEPTH) {
            return Some(None);
        }
        let own = own.to_string();
        Some((lenient || own.len() <= MAX_OWN).then(|| Self::made(tool, encoded, width, &own)).flatten())
    }

    fn made(tool: &str, encoded: &[u8], width: f64, own: &str) -> Option<DraftThing> {
        let (x, y) = points::first(encoded)?;
        let points = points::shifted(encoded, (-x, -y))?.into();
        let rest = Rest { tool: tool.into(), points, width: Num(width), own: own.into() };
        Some(DraftThing { corner: Corner { page: "".into(), x, y }, rest })
    }

    fn picture(raw: &Value, encoded: &[u8]) -> Option<DraftThing> {
        let p = points::decode(encoded).filter(|p| p.len() == 6)?;
        let src = raw.get("src")?.as_str()?;
        if src.len() != 40 || !src.bytes().all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f')) {
            return None;
        }
        let size = raw.get("size")?.as_array()?.iter().map(Value::as_u64).collect::<Option<Vec<_>>>()?;
        if size.len() != 2 || size.iter().any(|side| !(1..=MAX_SIDE).contains(side)) || size[0] * size[1] > MAX_PIXELS {
            return None;
        }
        let rot = raw.get("rot").map_or(Some(0), Value::as_u64).filter(|rot| *rot <= 3)?;
        let crop = match raw.get("crop").filter(|crop| !crop.is_null()) {
            None => vec![0.0; 4],
            Some(crop) => crop.as_array()?.iter().map(Value::as_f64).collect::<Option<Vec<_>>>()?,
        };
        if crop.len() != 4 || crop.iter().any(|side| *side < 0.0) {
            return None;
        }
        let shown = [size[0] as f64 - crop[0] - crop[2], size[1] as f64 - crop[1] - crop[3]];
        let shown = if rot % 2 == 1 { [shown[1], shown[0]] } else { shown };
        let sides = [p[3] - p[0], p[4] - p[1]];
        if shown.iter().any(|one| *one < 1.0 - 1e-6) || sides.iter().any(|one| *one < MIN_SHOWN) {
            return None;
        }
        let range = |at: usize| ((sides[at] - SLACK) / shown[at], (sides[at] + SLACK) / shown[at]);
        let ((low, high), (other_low, other_high)) = (range(0), range(1));
        if low.max(other_low) > high.min(other_high) {
            return None;
        }
        let mut own = json!({"src": src, "size": size});
        if crop.iter().any(|side| *side != 0.0) {
            own["crop"] = json!(crop);
        }
        if rot > 0 {
            own["rot"] = json!(rot);
        }
        let flat = points::encode(&[p[0], p[1], 0.0, p[3], p[4], 0.0])?;
        Self::made(PICTURE, &flat, 1.0, &own.to_string())
    }

    /// 上下的正中，单位 1/8。
    pub fn middle(&self) -> f64 {
        self.corner.y as f64 + points::middle(&self.rest.points)
    }

    /// 整块的坐标换成 `page` 里的。
    pub fn onto(self, page: &str, (x, y): (i64, i64)) -> DraftThing {
        let own = slid(&self.rest.own, (-x, -y)).into();
        let corner = Corner { page: page.into(), x: self.corner.x - x, y: self.corner.y - y };
        DraftThing { corner, rest: Rest { own, ..self.rest } }
    }
}

/// 自己的字段里像橡皮遮罩的 `m` 跟着挪 `shift`（单位 1/8）。看不出是遮罩的不动。
pub fn slid(own: &str, shift: (i64, i64)) -> Cow<'_, str> {
    if shift == (0, 0) || !own.contains("\"m\":") {
        return own.into();
    }
    let mut own: Value = serde_json::from_str(own).unwrap_or_default();
    let whole = own.get("m").and_then(Value::as_array).map_or(0, Vec::len);
    let Some(mut chains) = mask(own.get("m"), true).filter(|chains| !chains.is_empty() && chains.len() == whole) else {
        return own.to_string().into();
    };
    slide(&mut chains, shift);
    own["m"] = chains.iter().map(|chain| chain.iter().map(|one| one.0).collect::<Vec<_>>()).collect();
    own.to_string().into()
}

/// 旧页面不认识这一种，发来的缺自己的字段：照 `known` 原来的补。补不出来的返回 None，不能存成钢笔。
/// `back`：撤销删除发来的。
pub fn completed<'a>(raw: &'a Value, known: Option<&Rest>, back: bool) -> Option<Cow<'a, Value>> {
    let own = own_fields(raw);
    let lost = unregistered(raw).is_some() && !has_own(&own);
    let Some(known) = known else { return (!lost || !back).then_some(Cow::Borrowed(raw)) };
    let same = raw.get("tool").and_then(Value::as_str) == Some(&known.tool);
    let empty = if &*known.tool == PICTURE {
        same && ["src", "size"].iter().all(|key| raw.get(key).is_none())
    } else {
        !has_own(&own) && raw.get("tool").and_then(Value::as_str) != Some(PICTURE)
    };
    if !empty && (!same || &*known.tool == PICTURE) {
        return Some(Cow::Borrowed(raw));
    }
    let mut whole = raw.as_object()?.clone();
    if empty {
        whole.insert("tool".into(), (*known.tool).into());
        whole.insert("w".into(), known.width.0.into());
        ["m", "cut"].iter().for_each(|key| drop(whole.remove(*key)));
    }
    let fields: Map<String, Value> = serde_json::from_str(&known.own).ok()?;
    for (key, value) in fields {
        whole.entry(key).or_insert(value);
    }
    Some(Cow::Owned(whole.into()))
}

/// 不成对的代理项（半个表情）在 JSON 里写成 `\ud83d`，解析会失败。换成「�」，别的一个字节不动。
pub fn well_formed(text: &str) -> Cow<'_, str> {
    let unit = |at: usize| {
        let digits = text.as_bytes().get(at..at + 6)?.strip_prefix(b"\\u")?;
        u16::from_str_radix(std::str::from_utf8(digits).ok()?, 16).ok()
    };
    let (mut out, mut from, mut at) = (String::new(), 0, 0);
    while let Some(next) = text[at..].find('\\') {
        at += next;
        match unit(at) {
            Some(0xd800..=0xdbff) if matches!(unit(at + 6), Some(0xdc00..=0xdfff)) => at += 12,
            Some(0xd800..=0xdfff) => {
                out.push_str(&text[from..at]);
                out.push_str("\\ufffd");
                at += 6;
                from = at;
            }
            _ => at += text[at + 1..].chars().next().map_or(1, |one| 1 + one.len_utf8()),
        }
    }
    if from == 0 {
        return text.into();
    }
    out.push_str(&text[from..]);
    out.into()
}

/// 读一段 JSON，半个表情不算坏。
pub fn parse_json(text: &str) -> serde_json::Result<Value> {
    serde_json::from_str(text).or_else(|exc| match well_formed(text) {
        Cow::Owned(fixed) => serde_json::from_str(&fixed),
        Cow::Borrowed(_) => Err(exc),
    })
}

/// 整块坐标里的点列：加上第一个点和这一页的位置。
pub fn placed(thing: &Thing, shift: (i64, i64)) -> Option<Vec<u8>> {
    let corner = &thing.corner.value;
    points::shifted(&thing.rest.value.points, (corner.x.checked_add(shift.0)?, corner.y.checked_add(shift.1)?))
}
