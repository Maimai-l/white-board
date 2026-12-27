//! 文档板的页：原件的页照元数据里的，插入的空白页各是一样东西（[`crate::item::PageBody`]），和笔迹一样能删、能合。
//!
//! 笔迹记的是「哪一页」和页内的位置，交给网页和写文件时才换成整块的坐标：插页、删页不动任何一笔。
//! 每页占的位置和 whiteboard/models.py 的 `doc_layers` 一样：自上而下，中间空 24，按最宽的一页居中。

use std::collections::HashMap;

use serde_json::{json, Value};

use crate::clock::Stamp;
use crate::meta::cents;
use crate::points::QUANT;
use crate::wire::crc;

pub(crate) const GAP: f64 = 24.0;
/// 再多就不能插入了，和 models.MAX_DOC_PAGES 一样。合并时两边加起来超过了照样都留。
pub const MAX_PAGES: usize = 400;

type Size = (f64, f64);

/// 插入的一页接在哪一页后面：空的是最前面，`@3` 是原件的第 4 页（从 0 起），其他是插入的那一页的编号。
pub fn original(index: usize) -> Box<str> {
    format!("@{index}").into()
}

/// 插入的一页在版面的名字里怎么写。
pub fn tag(id: &str) -> String {
    format!("{:08x}", crc(id.as_bytes()))
}

#[derive(Clone, Debug, PartialEq)]
pub struct Spot {
    pub id: Box<str>,
    pub size: Size,
    /// 左上角
    pub x: f64,
    pub y: f64,
    /// 原件的第几页；插入的没有
    pub base: Option<usize>,
}

impl Spot {
    /// 页内的位置差这么多，单位 1/8：取整了才能来回换都不走样。
    fn shift(&self) -> (i64, i64) {
        ((self.x * QUANT).round() as i64, (self.y * QUANT).round() as i64)
    }
}

/// 看得见的页，自上而下。
#[derive(Clone, Debug, PartialEq)]
pub struct Layout {
    pub spots: Vec<Spot>,
    places: HashMap<Box<str>, usize>,
}

/// 插入的一页，排位置用。
pub struct Added<'a> {
    pub id: &'a str,
    pub after: &'a str,
    pub size: Size,
    pub at: Stamp,
    pub visible: bool,
}

impl Layout {
    /// 两台插在同一页后面：都在，后插的在前，每台排得一样。删掉的页照样占着次序，接在它后面的不会跑走。
    pub fn new(base: &[Size], mut added: Vec<Added>) -> Layout {
        added.sort_unstable_by(|a, b| (b.at, b.id).cmp(&(a.at, a.id)));
        let mut after: HashMap<&str, Vec<usize>> = HashMap::new();
        for (index, one) in added.iter().enumerate() {
            after.entry(one.after).or_default().push(index);
        }
        let mut order: Vec<(Box<str>, Size, Option<usize>)> = Vec::new();
        let mut reached = vec![false; added.len()];
        let mut follow = |from: &str, order: &mut Vec<_>| {
            let mut stack: Vec<usize> = after.get(from).into_iter().flatten().rev().copied().collect();
            while let Some(index) = stack.pop() {
                if std::mem::replace(&mut reached[index], true) {
                    continue;
                }
                let one = &added[index];
                if one.visible {
                    order.push((one.id.into(), one.size, None));
                }
                stack.extend(after.get(one.id).into_iter().flatten().rev());
            }
        };
        follow("", &mut order);
        for (index, size) in base.iter().enumerate() {
            let id = original(index);
            order.push((id.clone(), *size, Some(index)));
            follow(&id, &mut order);
        }
        // 接的那一页还没收到：先放在最后，收到了再归位
        for (one, _) in added.iter().zip(&reached).filter(|(one, reached)| one.visible && !**reached) {
            order.push((one.id.into(), one.size, None));
        }
        let widest = order.iter().map(|(_, size, _)| size.0).fold(0.0, f64::max);
        let mut y = 0.0;
        let place = |(id, size, base): (Box<str>, Size, Option<usize>)| {
            let spot = Spot { id, size, x: cents((widest - size.0) / 2.0), y: cents(y), base };
            y += size.1 + GAP;
            spot
        };
        let spots: Vec<Spot> = order.into_iter().map(place).collect();
        let places = spots.iter().enumerate().map(|(index, spot)| (spot.id.clone(), index)).collect();
        Layout { spots, places }
    }

    pub fn has(&self, page: &str) -> bool {
        self.places.contains_key(page)
    }

    /// 这份版面的名字：看得见的有哪几张插入的页，每张 8 个字符。原件的页总在，插入的删了也还记着，
    /// 所以照名字就能重新排出来（[`tag`]），不用另外存以前的版面。
    pub fn name(&self) -> String {
        self.spots.iter().filter(|spot| spot.base.is_none()).map(|spot| tag(&spot.id)).collect()
    }

    /// 这一页的位置。还没收到的页上的笔迹先跟着最后一页。
    pub fn shift(&self, page: &str) -> (i64, i64) {
        self.places.get(page).map(|&index| &self.spots[index]).or(self.spots.last()).map_or((0, 0), Spot::shift)
    }

    /// 中心在 `y`（单位 1/8）的归哪一页，规则同 docs.group_by_page。
    pub fn nearest(&self, y: f64) -> &str {
        let y = y / QUANT;
        let away = |spot: &Spot| (spot.y - y).max(y - spot.y - spot.size.1).max(0.0);
        let nearest = self.spots.iter().min_by(|a, b| away(a).total_cmp(&away(b)));
        nearest.map_or("", |spot| &spot.id)
    }

    /// 把插入的页放回元数据里，网页和旧文件看到的还是一整份。
    pub fn show(&self, meta: &mut Value) {
        if self.spots.iter().all(|spot| spot.base.is_some()) {
            return;
        }
        let doc = &meta["data"]["doc"];
        let (sources, layers) = (sources(doc), meta["layers"].as_array().cloned().unwrap_or_default());
        let source = |spot: &Spot| sources.get(spot.base?).copied().flatten();
        let sources: Vec<Option<u64>> = self.spots.iter().map(source).collect();
        let shown = self.spots.iter().map(|spot| {
            let mut layer = spot.base.and_then(|base| layers.get(base).cloned()).unwrap_or(json!({"sheet": true}));
            for (key, value) in [("x", spot.x), ("y", spot.y), ("width", spot.size.0), ("height", spot.size.1)] {
                layer[key] = value.into();
            }
            layer
        });
        meta["layers"] = shown.collect::<Vec<_>>().into();
        meta["data"]["doc"]["pages"] = self.spots.iter().map(|spot| json!([spot.size.0, spot.size.1])).collect();
        set_sources(&mut meta["data"]["doc"], &sources);
        let width = self.spots.iter().map(|spot| spot.size.0).fold(0.0, f64::max);
        let height = self.spots.iter().map(|spot| spot.size.1 + GAP).sum::<f64>() - GAP;
        meta["canvas"] = json!({"mode": "fixed", "width": cents(width), "height": cents(height)});
    }
}

fn sizes(doc: &Value) -> Option<Vec<Size>> {
    let size = |page: &Value| {
        let page = page.as_array().filter(|page| page.len() == 2)?;
        let good = |value: &Value| value.as_f64().filter(|one| *one > 0.0 && *one < 1e6);
        Some((good(&page[0])?, good(&page[1])?))
    };
    doc.get("pages")?.as_array()?.iter().map(size).collect::<Option<Vec<_>>>().filter(|sizes| !sizes.is_empty())
}

/// 每一页是原件的哪一页，空白页是 None。没写就是一页对一页。
fn sources(doc: &Value) -> Vec<Option<u64>> {
    let count = doc.get("pages").and_then(Value::as_array).map_or(0, Vec::len);
    match doc.get("src").and_then(Value::as_array).filter(|src| src.len() == count) {
        Some(src) => src.iter().map(Value::as_u64).collect(),
        None => (0..count as u64).map(Some).collect(),
    }
}

fn set_sources(doc: &mut Value, sources: &[Option<u64>]) {
    if sources.iter().enumerate().all(|(index, one)| *one == Some(index as u64)) {
        doc.as_object_mut().map(|doc| doc.remove("src"));
    } else {
        doc["src"] = json!(sources);
    }
}

/// 文档板原件的页；不是文档板时返回 None。
pub fn base(meta: &Value) -> Option<Vec<Size>> {
    let sizes = sizes(meta.get("data")?.get("doc")?)?;
    (meta.get("layers")?.as_array()?.len() == sizes.len()).then_some(sizes)
}

/// 有哪些页，比较两份元数据的页一不一样用。
pub fn outline(meta: &Value) -> Option<(Vec<Size>, Vec<Option<u64>>)> {
    Some((base(meta)?, sources(&meta["data"]["doc"])))
}

/// 从一整份元数据里把插入的空白页拿出来，只留原件的页。返回每张空白页接在原件的第几页后面（None 是最前）和大小。
pub fn split(meta: &mut Value) -> Vec<(Option<usize>, Size)> {
    let Some((all, from)) = outline(meta).filter(|(_, from)| from.iter().any(Option::is_none)) else {
        return Vec::new();
    };
    let layers = meta["layers"].as_array().cloned().unwrap_or_default();
    let (mut added, mut kept, mut left) = (Vec::new(), Vec::new(), Vec::new());
    for ((size, source), layer) in all.into_iter().zip(from).zip(layers) {
        if source.is_none() {
            added.push((kept.len().checked_sub(1), size));
        } else {
            kept.push(size);
            left.push((source, layer));
        }
    }
    if kept.is_empty() {
        return Vec::new(); // 一页原件也没有，不是文档板
    }
    let (from, mut layers): (Vec<_>, Vec<_>) = left.into_iter().unzip();
    let layout = Layout::new(&kept, Vec::new());
    for (layer, spot) in layers.iter_mut().zip(&layout.spots) {
        (layer["x"], layer["y"]) = (spot.x.into(), spot.y.into());
    }
    meta["layers"] = layers.into();
    meta["data"]["doc"]["pages"] = kept.iter().map(|size| json!([size.0, size.1])).collect();
    set_sources(&mut meta["data"]["doc"], &from);
    added
}
