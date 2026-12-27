//! 和一台不用内核的 Mac 合并（peer.rs）：把它那一份读成改动，再把差的写成它认得的操作。
//!
//! 这里的 `self` 是「Mac 上次的样子」那一份，不是 iPad 自己的。

use std::collections::{BTreeSet, HashMap, HashSet};
use std::sync::Arc;

use serde_json::{json, Map, Value};

use super::{Board, Staged};
use crate::clock::{Clock, Num, Stamp};
use crate::item::{Body, Draft, Item, PageBody, Wire};
use crate::meta::Meta;
use crate::pages::{self, Layout};
use crate::points::QUANT;
use crate::things::PICTURE;
use crate::wbz::Opened;

/// Mac 的那份和 `self` 是什么关系。
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Since {
    /// 接着这一份改的：少了的就是删掉了
    This,
    /// 不是接着这一份改的（恢复了备份、换回了旧文件）：这里有、它没有的都留着，它有的也都在
    Another,
    /// 这一份是自己的，没有它上次的样子可比：同上，只是它更旧的话，这里删掉了的不拿回来
    Unknown,
}

/// 它那份版面上的每一页是这边的哪一页，和它那边已经没有了的插入页。
struct Paired {
    layout: Layout,
    dropped: Vec<Box<str>>,
}

/// 两串插入的页，次序不变，配成得分最高的几对。得分是 0 的不能配。
fn pair_up(a: &[usize], b: &[usize], score: impl Fn(usize, usize) -> u64) -> Vec<(usize, usize)> {
    let mut best = vec![vec![0u64; b.len() + 1]; a.len() + 1];
    for i in (0..a.len()).rev() {
        for j in (0..b.len()).rev() {
            let one = score(a[i], b[j]);
            let paired = if one > 0 { one + best[i + 1][j + 1] } else { 0 };
            best[i][j] = paired.max(best[i + 1][j]).max(best[i][j + 1]);
        }
    }
    let (mut i, mut j, mut out) = (0, 0, Vec::new());
    while i < a.len() && j < b.len() {
        let one = score(a[i], b[j]);
        if one > 0 && best[i][j] == one + best[i + 1][j + 1] {
            out.push((a[i], b[j]));
            (i, j) = (i + 1, j + 1);
        } else if best[i][j] == best[i + 1][j] {
            i += 1;
        } else {
            j += 1;
        }
    }
    out
}

/// 按原件的页隔开，每一段里是插入的页。
fn gaps(blank: impl Iterator<Item = bool>) -> Vec<Vec<usize>> {
    let mut out = vec![Vec::new()];
    for (index, blank) in blank.enumerate() {
        if blank {
            out.last_mut().expect("至少有一段").push(index);
        } else {
            out.push(Vec::new());
        }
    }
    out
}

/// Mac 照 `steps` 插页、删页之后，`board` 上的每样东西各跟着挪了多少（1/8）。跟着那一页删掉的没有。
///
/// 它不记谁写在哪一页，每次都照位置现算（whiteboard/doc_pages.py）：长过了界的文字框，两边算的会不一样。
fn moved_there(board: &Board, from: &Layout, steps: &[PageStep]) -> HashMap<Box<str>, (f64, i64)> {
    let middle = |item: &Item| Some(item.draft()?.middle() + board.shift(item).1 as f64);
    let mut out: HashMap<Box<str>, (f64, i64)> =
        board.shown().into_iter().filter_map(|item| Some((item.id.clone(), (middle(item)?, 0)))).collect();
    let mut sizes: Vec<(f64, f64)> = from.spots.iter().map(|spot| spot.size).collect();
    for step in steps {
        let now = Layout::new(&sizes, Vec::new());
        let index: HashMap<&str, usize> = now.spots.iter().enumerate().map(|(i, spot)| (&*spot.id, i)).collect();
        let (at, size, gone) = match *step {
            PageStep::Delete(at) => (at, sizes.remove(at), true),
            PageStep::Insert(at, size) => {
                sizes.insert(at, size);
                (at, size, false)
            }
        };
        let step = ((size.1 + pages::GAP) * QUANT).round();
        let step = if gone { -step } else { step };
        out.retain(|_, (middle, moved)| {
            let on = index[now.nearest(*middle)];
            if on >= at {
                (*middle, *moved) = (*middle + step, *moved + step as i64);
            }
            !(gone && on == at)
        });
    }
    out
}

/// 插在第几页、删第几页。
enum PageStep {
    Delete(usize),
    Insert(usize, (f64, f64)),
}

/// 不算它那一页在哪里，这样东西的样子。
fn looks(item: &Item) -> String {
    let words = serde_json::to_string(&Wire(item, (0, 0))).expect("都是能写成 JSON 的值");
    words + item.on()
}

impl Board {
    /// 换成 Mac 现在的样子 `theirs`，差别记成一次改动，盖它最后改动的时间。返回有没有变。
    ///
    /// 它那份不是接着这一份改的，又比这一份旧时，两边不一样的留这里的；字不管新旧，两边有的都在。
    /// 读不出来的一笔都没有才收。
    pub fn absorb(&mut self, theirs: &Opened, since: Since, replica: u64) -> Result<bool, String> {
        let updated = theirs.meta.get("updated").and_then(Value::as_f64).unwrap_or(0.0).max(0.001);
        let mut clock = Clock::new(replica);
        clock.observe(self.latest());
        let at = clock.tick((updated * 1000.0) as u64);
        let keep = since != Since::This;
        let older = keep && updated < self.meta.updated.0;

        let read = |(index, raw)| Draft::parse(raw, true).ok_or_else(|| format!("第 {} 笔读不出来", index + 1));
        let drafts = theirs.strokes.iter().enumerate().map(read).collect::<Result<Vec<_>, String>>()?;
        let mut next = self.clone();
        let paired = next.pair_pages(&theirs.meta, &drafts, at)?;
        let mut changed = paired.is_some();

        let mut staged = Staged::new();
        let mut there = HashSet::new();
        for (index, draft) in drafts.into_iter().enumerate() {
            let n = draft.n.unwrap_or(index as i64);
            let old = next.items.get(&draft.id).cloned();
            there.insert(draft.id.clone());
            let layout = paired.as_ref().map(|paired| &paired.layout).or(next.layout.as_ref());
            let draft = draft.placed(layout, old.as_ref().and_then(|old| old.draft()).as_ref());
            let draft = draft.ok_or("位置不合法")?;
            let Some(old) = old else {
                let item = Item::new(draft, n, at).ok_or("内容不合法")?;
                staged.insert(item.id.clone(), item);
                continue;
            };
            let mut item = (*old).clone();
            if older && since == Since::Unknown && !old.alive() {
                continue;
            }
            if keep {
                item.update_keeping_words(draft.clone(), at, older).ok_or("同一个编号上换了一种内容")?;
            }
            if !older {
                let marks = draft.marks.clone();
                if !keep {
                    item.update(draft, at).ok_or("同一个编号上换了一种内容")?;
                }
                item.mark(at, marks);
                item.set_order(at, n);
            }
            if !item.alive() {
                item.revive(at);
            }
            if item.log != old.log {
                staged.insert(item.id.clone(), item);
            }
        }
        if !keep {
            let gone: Vec<_> = next.shown().into_iter().filter(|item| !there.contains(&item.id)).cloned().collect();
            for item in gone {
                let mut item = (*item).clone();
                item.remove(at);
                staged.insert(item.id.clone(), item);
            }
        }
        changed |= !staged.is_empty();

        let mut raw = theirs.meta.clone();
        pages::split(&mut raw);
        if !older {
            changed |= next.meta.become_like(&Meta::lenient(&raw, theirs.version, at, updated), at);
        }
        if !next.alive() {
            next.meta.log.raise(at); // 它那边还在：删掉过又拿回来了
            changed = true;
        }
        next.meta.updated = next.meta.updated.max(Num(updated));
        if !changed {
            *self = next;
            return Ok(false);
        }
        next.latest = next.latest.max(at.time);
        next.commit(at, staged, updated);
        for page in paired.iter().filter(|_| !keep).flat_map(|paired| &paired.dropped) {
            next.drop_page(page, at).ok_or("要删的页不在")?;
        }
        next.arrange();
        *self = next;
        Ok(true)
    }

    /// 两边的页对起来：原件的页一一对应，插入的页按次序、大小和上面写着什么来认。它多出来的在这里插上。
    /// 页都一样时返回 None。
    fn pair_pages(&mut self, meta: &Value, drafts: &[Draft], at: Stamp) -> Result<Option<Paired>, String> {
        let theirs = pages::outline(meta);
        if pages::outline(&self.shown_meta()) == theirs {
            return Ok(None);
        }
        let (Some(ours), Some((sizes, sources))) = (&self.layout, theirs) else {
            return Err("一边是文档，另一边不是".into());
        };
        let (left, right) =
            (gaps(ours.spots.iter().map(|spot| spot.base.is_none())), gaps(sources.iter().map(Option::is_none)));
        if left.len() != right.len() {
            return Err("原件的页数不一样".into());
        }
        // 它那一页上，有几样上次在这里的哪一页。两次都照位置算：它插页时就是照位置挪的
        let boxes = Layout::new(&sizes, Vec::new());
        let index: HashMap<&str, usize> = boxes.spots.iter().enumerate().map(|(i, spot)| (&*spot.id, i)).collect();
        let mut votes: HashMap<(&str, usize), u64> = HashMap::new();
        for draft in drafts {
            let old = self.items.get(&draft.id).filter(|item| item.alive());
            if let Some((item, was)) = old.and_then(|item| Some((item, item.draft()?))) {
                let was = ours.nearest(was.middle() + self.shift(item).1 as f64);
                *votes.entry((was, index[boxes.nearest(draft.middle())])).or_default() += 1;
            }
        }
        let score = |a: usize, b: usize| {
            let spot = &ours.spots[a];
            let same = spot.size == sizes[b];
            if same {
                1 + 1000 * votes.get(&(&*spot.id, b)).copied().unwrap_or(0)
            } else {
                0
            }
        };
        let mut ids: Vec<Option<Box<str>>> = vec![None; sizes.len()];
        for (index, base) in
            sources.iter().enumerate().filter(|(_, source)| source.is_some()).map(|(i, _)| i).enumerate()
        {
            ids[base] = Some(pages::original(index));
        }
        for (a, b) in left.iter().zip(&right) {
            for (mine, one) in pair_up(a, b, score) {
                ids[one] = Some(ours.spots[mine].id.clone());
            }
        }
        let kept: HashSet<&str> = ids.iter().flatten().map(|id| &**id).collect();
        let dropped = ours.spots.iter().filter(|spot| !kept.contains(&*spot.id)).map(|spot| spot.id.clone()).collect();
        let mut order: Vec<Box<str>> = Vec::new();
        for (index, id) in ids.into_iter().enumerate() {
            let id = id.unwrap_or_else(|| {
                let id: Box<str> = format!("page.{:x}.{:x}.{index}", at.time, at.replica).into();
                let (width, height) = (Num(sizes[index].0), Num(sizes[index].1));
                let after = order.last().cloned().unwrap_or_default();
                self.keep(Arc::new(Item::page(&id, PageBody { after, width, height }, at)));
                id
            });
            order.push(id);
        }
        let seen: HashSet<&str> = order.iter().map(|id| &**id).collect();
        let layout = self.laid_out(|page| seen.contains(&*page.id)).ok_or("不是文档")?;
        if !layout.spots.iter().map(|spot| &spot.id).eq(order.iter()) {
            return Err("页的次序对不上".into());
        }
        Ok(Some(Paired { layout, dropped }))
    }

    /// 用到的图片。
    pub fn pictures(&self) -> Vec<String> {
        let own = |item: &Arc<Item>| match &item.body {
            Body::Thing(thing) if &*thing.rest.value.tool == PICTURE => {
                serde_json::from_str(&thing.rest.value.own).ok()
            }
            _ => None,
        };
        let sources = self.shown().into_iter().filter_map(own);
        sources.filter_map(|own: Value| own["src"].as_str().map(String::from)).collect()
    }

    /// 从这一份变成 `after`，Mac 要做的：`{"delete"}`，或者 `{"pages", "remove", "put", "meta"}` 里有的几样。
    /// 不用做什么时返回 None。
    ///
    /// `pages` 先做，一步一步来：`["delete", 第几页]`、`["insert", 插在第几页, 宽, 高]`，后面的内容跟着挪，
    /// 和 Mac 自己插页、删页一样。`put` 里的位置是做完之后的。
    pub fn steps_to(&self, after: &Board) -> Option<Value> {
        if !after.alive() {
            return self.alive().then(|| json!({"delete": true}));
        }
        let mut out = Map::new();
        let mut moved = None;
        if let (Some(from), Some(to)) = (&self.layout, &after.layout) {
            let mut now: Vec<&str> = from.spots.iter().map(|spot| &*spot.id).collect();
            let mut steps = Vec::new();
            for index in (0..now.len()).rev().filter(|index| !to.has(&from.spots[*index].id)) {
                steps.push(PageStep::Delete(index));
                now.remove(index);
            }
            for (index, spot) in to.spots.iter().enumerate() {
                if now.get(index) != Some(&&*spot.id) {
                    steps.push(PageStep::Insert(index, spot.size));
                    now.insert(index, &spot.id);
                }
            }
            if !steps.is_empty() {
                moved = Some(moved_there(self, from, &steps));
                let told = steps.iter().map(|step| match step {
                    PageStep::Delete(at) => json!(["delete", at]),
                    PageStep::Insert(at, size) => json!(["insert", at, size.0, size.1]),
                });
                out.insert("pages".into(), told.collect());
            }
        }
        let there: BTreeSet<&str> = after.shown().iter().map(|item| &*item.id).collect();
        let gone: Vec<&str> = self.shown().iter().map(|item| &*item.id).filter(|id| !there.contains(id)).collect();
        if !gone.is_empty() {
            out.insert("remove".into(), json!(gone));
        }
        let same = |item: &Item| {
            let old = self.items.get(&item.id).filter(|old| old.alive());
            old.is_some_and(|old| {
                // 它挪完还差一点（取整）的不算
                let there = moved.as_ref().is_none_or(|moved| {
                    let (was, now) = (self.shift(old), after.shift(item));
                    moved
                        .get(&item.id)
                        .is_some_and(|one| was.0 == now.0 && (was.1 + one.1 - now.1).abs() <= QUANT as i64)
                });
                there && (old.log == item.log || looks(old) == looks(item))
            })
        };
        let put: Vec<Wire> =
            after.shown().into_iter().filter(|item| !same(item)).map(|item| after.wire(item)).collect();
        if !put.is_empty() {
            out.insert("put".into(), json!(put));
        }
        let meta = self.patch_to(after);
        if !meta.is_empty() {
            out.insert("meta".into(), meta.into());
        }
        (!out.is_empty()).then(|| out.into())
    }

    /// 元数据里要改的。画布和文档的页由 `pages` 管。
    fn patch_to(&self, after: &Board) -> Map<String, Value> {
        let (old, new) = (self.meta.json(""), after.meta.json(""));
        let mut out = Map::new();
        let keys = ["name", "background", "layers"].into_iter().filter(|key| *key != "layers" || self.layout.is_none());
        for key in keys.filter(|key| old[*key] != new[*key]) {
            out.insert(key.into(), new[key].clone());
        }
        let empty = Map::new();
        let (old, new) = (old["data"].as_object().unwrap_or(&empty), new["data"].as_object().unwrap_or(&empty));
        let keys: BTreeSet<&String> = old.keys().chain(new.keys()).filter(|key| *key != "doc").collect();
        let data: Map<String, Value> = keys
            .into_iter()
            .filter(|key| old.get(*key) != new.get(*key))
            .map(|key| (key.clone(), new.get(key).cloned().unwrap_or(Value::Null)))
            .collect();
        if !data.is_empty() {
            out.insert("data".into(), data.into());
        }
        out
    }
}
