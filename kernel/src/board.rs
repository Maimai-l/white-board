//! 一块白板：内容、给网页补发用的操作历史、和别的设备合并。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet, VecDeque};
use std::sync::Arc;

use serde::{Serialize, Serializer};
use serde_json::{json, Value};

use crate::clock::{Clock, Have, Num, Stamp};
use crate::item::{is_id, mask, Draft, Item, Tag, Wire};
use crate::meta::Meta;
use crate::wire::Changes;

/// 给断线的网页补发用的历史：最多这么多条、这么多字节，再旧的让它重取整块
const HISTORY: usize = 4000;
const HISTORY_BYTES: usize = 64 << 20;
/// 记住多少条做过的操作（重发的不再做）
const CIDS: usize = 10_000;

#[derive(Clone, Debug, PartialEq)]
pub enum Receipt {
    Applied { seq: u64, op: Arc<str> },
    Unchanged { seq: u64 },
    Rejected { seq: u64, reason: &'static str },
}

#[derive(Clone, Debug, Default)]
pub struct Cids {
    order: VecDeque<Box<str>>,
    known: HashSet<Box<str>>,
}

impl Cids {
    pub fn add(&mut self, cid: &str) {
        if !cid.is_empty() && self.known.insert(cid.into()) {
            self.order.push_back(cid.into());
            if self.order.len() > CIDS {
                self.order.pop_front().map(|old| self.known.remove(&old));
            }
        }
    }

    pub fn iter(&self) -> impl ExactSizeIterator<Item = &Box<str>> {
        self.order.iter()
    }
}

#[derive(Clone, Debug, Default)]
struct Unsaved {
    items: BTreeSet<Box<str>>,
    meta: bool,
    cids: Vec<Box<str>>,
}

/// 上次存盘以来的全部改动，接在文件后面的一段（disk.rs）。
pub struct Segment {
    pub changes: Changes,
    pub cids: Vec<Box<str>>,
    pub alive: bool,
}

#[derive(Clone, Debug)]
pub struct Board {
    pub id: Box<str>,
    /// 每次载入换一个：旧的 seq 接不上
    pub epoch: Box<str>,
    pub seq: u64,
    /// 每次有东西要存加一
    pub version: u64,
    pub meta: Meta,
    pub cids: Cids,
    items: HashMap<Box<str>, Arc<Item>>,
    /// 每个号按时间排的：哪一刻动了哪样。找别人缺的只看他没有的那一截，不用从头扫
    by_time: HashMap<u64, BTreeSet<(u64, Box<str>)>>,
    /// 上次存盘以来动过的
    unsaved: Unsaved,
    have: Have,
    /// 见过的最晚的时间
    latest: u64,
    next_n: i64,
    history: VecDeque<(u64, Arc<str>)>,
    history_bytes: usize,
}

/// 合并之后告诉网页的。
#[derive(Clone, Debug, Default)]
pub struct Merged {
    pub ops: Vec<Arc<str>>,
    /// 内容有没有变（包括看不见的，例如又知道了一次删除）
    pub changed: bool,
    /// 换了 epoch：序号变了，操作说不清，网页要重取整块
    pub reset: bool,
}

struct Op<'a, T: Serialize>(&'a str, Option<(&'a str, T)>, u64);

impl<T: Serialize> Serialize for Op<'_, T> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let mut map = to.serialize_map(None)?;
        map.serialize_entry("op", self.0)?;
        if let Some((key, value)) = &self.1 {
            map.serialize_entry(key, value)?;
        }
        map.serialize_entry("seq", &self.2)?;
        map.end()
    }
}

type Staged = BTreeMap<Box<str>, Item>;

impl Board {
    pub fn new(id: &str, epoch: String, meta: Meta) -> Board {
        let mut board = Board {
            id: id.into(),
            epoch: epoch.into(),
            seq: 0,
            version: 0,
            have: Have::of(meta.log.clone()),
            latest: meta.log.latest(),
            meta,
            cids: Cids::default(),
            items: HashMap::new(),
            by_time: HashMap::new(),
            unsaved: Unsaved::default(),
            next_n: 0,
            history: VecDeque::new(),
            history_bytes: 0,
        };
        board.version = 1;
        board
    }

    /// 从存盘的全部改动载入。
    pub fn load(changes: Changes, cids: Cids, epoch: String) -> Option<Board> {
        let mut board = Board::new(&changes.board, epoch, changes.meta?);
        board.have = changes.to;
        board.cids = cids;
        board.version = 0;
        for item in changes.items {
            board.keep(item);
        }
        board.unsaved = Unsaved::default();
        Some(board)
    }

    /// 载入时接上后面的一段：里面每样都是那时的整份，直接换上。
    pub fn replay(&mut self, changes: Changes) -> Option<()> {
        if changes.board != self.id {
            return None;
        }
        if let Some(meta) = changes.meta {
            self.latest = self.latest.max(meta.log.latest());
            self.meta = meta;
        }
        self.meta.updated = changes.updated;
        self.have = changes.to;
        for item in changes.items {
            self.keep(item);
        }
        self.unsaved = Unsaved::default();
        Some(())
    }

    /// 取走还没存的。没存成时别放回来，整块重写（`changes(空)` 什么都有）。
    pub fn take_unsaved(&mut self) -> Segment {
        let unsaved = std::mem::take(&mut self.unsaved);
        let items = unsaved.items.iter().filter_map(|id| self.items.get(id).cloned()).collect();
        let changes = Changes {
            board: self.id.clone(),
            from: Have::default(),
            to: self.have.clone(),
            updated: self.meta.updated,
            meta: unsaved.meta.then(|| self.meta.clone()),
            items,
        };
        Segment { changes, cids: unsaved.cids, alive: self.alive() }
    }

    fn keep(&mut self, item: Arc<Item>) {
        self.latest = self.latest.max(item.log.latest());
        self.next_n = self.next_n.max(item.n.value + 1);
        self.unsaved.items.insert(item.id.clone());
        let old = self.items.insert(item.id.clone(), item.clone());
        for at in old.iter().flat_map(|old| old.log.iter()).filter(|at| item.log.get(at.replica) != at.time) {
            if let Some(times) = self.by_time.get_mut(&at.replica) {
                times.remove(&(at.time, item.id.clone()));
            }
        }
        for at in item.log.iter() {
            self.by_time.entry(at.replica).or_default().insert((at.time, item.id.clone()));
        }
    }

    /// 元数据里除了「最近改过」的时间。那一项每次都变，不值得单独通知网页
    fn named(&self) -> Value {
        let mut meta = self.meta.json(&self.id);
        meta.as_object_mut().map(|meta| meta.remove("updated"));
        meta
    }

    /// 最晚的盖章，载入后本机的钟要排在它后面。
    pub fn latest(&self) -> u64 {
        self.latest.max(self.have.upto.latest())
    }

    /// 删除的人没见过的改动还在，板就还在。没删过的板不用一样一样看。
    pub fn alive(&self) -> bool {
        self.meta.seen == Have::default()
            || !self.meta.seen.covers("", &self.meta.log)
            || self.items.values().any(|item| !self.meta.seen.covers(&item.id, &item.log))
    }

    pub fn have(&self) -> &Have {
        &self.have
    }

    /// 包括删掉的。
    pub fn any(&self, id: &str) -> Option<&Item> {
        self.items.get(id).map(|item| &**item)
    }

    pub fn get(&self, id: &str) -> Option<&Item> {
        self.any(id).filter(|item| item.alive())
    }

    /// 看得见的，从下往上。
    pub fn shown(&self) -> Vec<&Arc<Item>> {
        let mut shown: Vec<_> = self.items.values().filter(|item| item.alive()).collect();
        shown.sort_unstable_by(|a, b| a.order(b));
        shown
    }

    pub fn item_count(&self) -> usize {
        self.items.len()
    }

    fn record(&mut self, kind: &str, body: Option<(&str, impl Serialize)>) -> Arc<str> {
        self.seq += 1;
        let op: Arc<str> = serde_json::to_string(&Op(kind, body, self.seq)).expect("都是能写成 JSON 的值").into();
        self.history_bytes += op.len();
        self.history.push_back((self.seq, op.clone()));
        while self.history.len() > HISTORY || (self.history_bytes > HISTORY_BYTES && self.history.len() > 1) {
            self.history_bytes -= self.history.pop_front().map_or(0, |(_, op)| op.len());
        }
        op
    }

    /// 历史里 `seq` 之后的，按先后。
    pub fn recent(&self, seq: u64) -> impl Iterator<Item = &Arc<str>> {
        self.history.iter().filter(move |(one, _)| *one > seq).map(|(_, op)| op)
    }

    /// `seq` 之后的操作；补不齐返回 None。
    pub fn ops_since(&self, epoch: &str, seq: u64) -> Option<Vec<Arc<str>>> {
        if epoch != &*self.epoch || seq > self.seq {
            return None;
        }
        let missed: Vec<_> = self.recent(seq).cloned().collect();
        (missed.len() as u64 == self.seq - seq).then_some(missed)
    }

    fn reset(&mut self, epoch: String) {
        self.epoch = epoch.into();
        self.history.clear();
        self.history_bytes = 0;
    }

    /// 本机的一条改动落定。
    fn commit(&mut self, at: Stamp, staged: Staged, now: f64) {
        for (_, item) in staged {
            self.keep(Arc::new(item));
        }
        self.settle(at, Some(now));
    }

    fn settle(&mut self, at: Stamp, now: Option<f64>) {
        self.have.upto.raise(at);
        self.version += 1;
        if let Some(now) = now {
            self.meta.updated = self.meta.updated.max(Num(now));
        }
    }

    /// 一条操作：整条接受或整条拒绝；同一个 `cid` 只生效一次。
    ///
    /// `before`：网页改之前看到的那几笔 `{编号: 整笔}`。和现在的不一样，就是别人在它不知道的时候改过。
    /// 一条操作可能记成两条（改了几笔，又有几笔从删除里回来），回执里是后一条。
    pub fn apply(&mut self, cid: &str, op: &Value, before: &Value, clock: &mut Clock, now_ms: u64) -> Receipt {
        let seq = self.seq;
        if self.cids.known.contains(cid) {
            return Receipt::Unchanged { seq };
        }
        let at = clock.tick(now_ms);
        match self.perform(op, before, at, now_ms as f64 / 1000.0) {
            Err(reason) => Receipt::Rejected { seq, reason },
            Ok(done) => {
                if !cid.is_empty() {
                    self.cids.add(cid);
                    self.unsaved.cids.push(cid.into());
                    self.version += 1;
                }
                done.map_or(Receipt::Unchanged { seq }, |op| Receipt::Applied { seq: self.seq, op })
            }
        }
    }

    fn perform(&mut self, op: &Value, before: &Value, at: Stamp, now: f64) -> Result<Option<Arc<str>>, &'static str> {
        const INVALID: &str = "invalid";
        let list = |key: &str| op.get(key).and_then(Value::as_array).ok_or(INVALID);
        let drafts = || {
            let drafts = list("strokes")?.iter().map(|raw| Draft::parse(raw, false)).collect::<Option<Vec<_>>>();
            drafts.filter(|drafts| !drafts.is_empty()).ok_or(INVALID)
        };
        let mut staged = Staged::new();
        // 这条操作里前面改过的，接着那一份改
        let current = |board: &Board, staged: &Staged, id: &str| {
            staged.get(id).cloned().or_else(|| board.items.get(id).map(|item| (**item).clone()))
        };
        let seen = |id: &str| {
            before.get(id).filter(|raw| !raw.is_null()).and_then(|raw| Draft::parse(raw, false)).map(Draft::unmarked)
        };
        let kind = op.get("op").and_then(Value::as_str).ok_or(INVALID)?;
        match kind {
            "add" | "restore" => {
                let keep_order = kind == "restore";
                let mut next = self.next_n;
                for draft in drafts()? {
                    let wanted = draft.n.filter(|_| keep_order);
                    let item = match current(self, &staged, &draft.id) {
                        // 已经有的不管；删掉的只有 restore（撤销）能要回来，重发的 add 不能
                        Some(item) if item.alive() || !keep_order => continue,
                        Some(mut item) => {
                            item.update(draft, at).ok_or(INVALID)?;
                            item.revive(at);
                            if let Some(n) = wanted {
                                item.set_order(at, n);
                            }
                            item
                        }
                        None => Item::new(draft, wanted.unwrap_or(next), at).ok_or(INVALID)?,
                    };
                    next = next.max(item.n.value + 1);
                    staged.insert(item.id.clone(), item);
                }
                let mut shown: Vec<_> = staged.values().collect();
                shown.sort_unstable_by(|a, b| a.order(b));
                self.finish("add", shown.is_empty(), at, now, staged.clone(), Some(("strokes", wires(&shown))))
            }
            "update" | "splice" => {
                let mut back = Staged::new();
                if kind == "update" {
                    for mut draft in drafts()?.into_iter().map(Draft::unmarked) {
                        let before = seen(&draft.id).filter(|before| *before != draft);
                        let Some(mut item) = current(self, &staged, &draft.id) else { continue };
                        // 改的人不知道它被删了：留下，带着这次改的
                        let gone = !item.alive();
                        if gone && before.is_none() {
                            continue;
                        }
                        if let Some(before) = before {
                            draft = draft.rebase(&before, &item.draft()).ok_or(INVALID)?;
                        }
                        if item.update(draft, at).ok_or(INVALID)? || gone {
                            item.revive(at);
                            if gone { &mut back } else { &mut staged }.insert(item.id.clone(), item);
                        }
                    }
                } else {
                    let id = op.get("id").and_then(Value::as_str).ok_or(INVALID)?;
                    let place = |key| op.get(key).and_then(Value::as_u64).map(|one| one as usize).ok_or(INVALID);
                    let words = op.get("ins").and_then(Value::as_str).unwrap_or_default();
                    if let Some(mut item) = current(self, &staged, id).filter(Item::alive) {
                        if item.splice(at, place("at")?, place("del")?, words).ok_or(INVALID)? {
                            staged.insert(item.id.clone(), item);
                        }
                    }
                }
                let mut done = Ok(None);
                for (kind, some) in [("update", staged), ("add", back)].into_iter().filter(|(_, some)| !some.is_empty())
                {
                    let shown: Vec<_> = some.values().collect();
                    done = self.finish(kind, false, at, now, some.clone(), Some(("strokes", wires(&shown))));
                }
                done
            }
            "remove" | "clear" => {
                let ids: Vec<Box<str>> = if kind == "clear" {
                    self.items.values().filter(|item| item.alive()).map(|item| item.id.clone()).collect()
                } else {
                    let read = |raw: &Value| raw.as_str().filter(|id| is_id(id)).map(Box::from);
                    list("ids")?.iter().map(read).collect::<Option<_>>().ok_or(INVALID)?
                };
                let mut gone = Vec::new();
                for id in ids {
                    if let Some(mut item) = current(self, &staged, &id).filter(Item::alive) {
                        // 删的人没见过别人后来改的：留下
                        if seen(&id).is_some_and(|before| before != item.draft()) {
                            continue;
                        }
                        item.remove(at);
                        staged.insert(id.clone(), item);
                        gone.push(id);
                    }
                }
                let body = (kind == "remove").then_some(("ids", &gone));
                self.finish(kind, gone.is_empty(), at, now, staged, body)
            }
            "mask" => {
                let mut changed = Vec::new();
                for raw in list("masks")? {
                    let id = raw.get("id").and_then(Value::as_str).filter(|id| is_id(id)).ok_or(INVALID)?;
                    let chains = mask(raw.get("m"), false).ok_or(INVALID)?;
                    let shown: Vec<Vec<f64>> = chains.iter().map(|one| one.iter().map(|n| n.0).collect()).collect();
                    if let Some(mut item) = current(self, &staged, id).filter(Item::alive) {
                        if item.set_mask(at, chains) {
                            staged.insert(item.id.clone(), item);
                            changed.push(json!({"id": id, "m": shown}));
                        }
                    }
                }
                self.finish("mask", changed.is_empty(), at, now, staged, Some(("masks", changed)))
            }
            "tag" => {
                let mut changed = Vec::new();
                for raw in list("tags")? {
                    let tag = Tag::parse(raw).ok_or(INVALID)?;
                    if let Some(mut item) = current(self, &staged, &tag.id).filter(Item::alive) {
                        if item.tag(at, tag.clone()) {
                            staged.insert(item.id.clone(), item);
                            changed.push(tag);
                        }
                    }
                }
                self.finish("tag", changed.is_empty(), at, now, staged, Some(("tags", changed)))
            }
            "meta" => {
                let changed = self.meta.patch(op.get("meta").ok_or(INVALID)?, at).ok_or(INVALID)?;
                self.unsaved.meta |= changed;
                let shown = self.meta.json(&self.id);
                self.finish("meta", !changed, at, now, staged, Some(("meta", shown)))
            }
            _ => Err(INVALID),
        }
    }

    fn finish(
        &mut self,
        kind: &str,
        nothing: bool,
        at: Stamp,
        now: f64,
        staged: Staged,
        body: Option<(&str, impl Serialize)>,
    ) -> Result<Option<Arc<str>>, &'static str> {
        if nothing {
            return Ok(None);
        }
        self.commit(at, staged, now);
        Ok(Some(self.record(kind, body)))
    }

    /// 服务端改元数据。`quiet`：不记操作，由调用方自己通知。不合法返回 None。
    pub fn edit_meta(
        &mut self,
        patch: &Value,
        quiet: bool,
        clock: &mut Clock,
        now_ms: u64,
    ) -> Option<Option<Arc<str>>> {
        let at = clock.tick(now_ms);
        if !self.meta.patch(patch, at)? {
            return Some(None);
        }
        self.unsaved.meta = true;
        // 改名、归档不改「最近改过」的时间
        self.settle(at, None);
        let shown = self.meta.json(&self.id);
        Some((!quiet).then(|| self.record("meta", Some(("meta", shown)))))
    }

    /// 整块换掉。不合法返回 None，内容不动。
    pub fn replace(
        &mut self,
        meta: &Value,
        strokes: &[Value],
        epoch: String,
        clock: &mut Clock,
        now_ms: u64,
    ) -> Option<()> {
        let at = clock.tick(now_ms);
        let now = now_ms as f64 / 1000.0;
        let next_meta = Meta::create(meta, at, now)?;
        let drafts = strokes.iter().map(|raw| Draft::parse(raw, false)).collect::<Option<Vec<_>>>()?;
        let mut staged = Staged::new();
        for (index, draft) in drafts.into_iter().enumerate() {
            let n = draft.n.unwrap_or(index as i64);
            let item = match self.items.get(&draft.id) {
                Some(old) => {
                    let (mut item, marks) = ((**old).clone(), draft.marks.clone());
                    item.update(draft, at)?;
                    item.mark(at, marks);
                    item.set_order(at, n);
                    if !item.alive() {
                        item.revive(at);
                    }
                    item
                }
                None => Item::new(draft, n, at)?,
            };
            staged.insert(item.id.clone(), item);
        }
        for item in self.items.values().filter(|item| item.alive()) {
            if !staged.contains_key(&item.id) {
                let mut item = (**item).clone();
                item.remove(at);
                staged.insert(item.id.clone(), item);
            }
        }
        self.meta.become_like(&next_meta, at);
        self.unsaved.meta = true;
        self.commit(at, staged, now);
        self.reset(epoch);
        Some(())
    }

    /// 删整块。内容先留着：别的设备可能还在上面写。
    pub fn delete(&mut self, clock: &mut Clock, now_ms: u64) {
        let at = clock.tick(now_ms);
        self.have.upto.raise(at);
        self.meta.log.raise(at);
        self.meta.seen.join(&self.have);
        self.unsaved.meta = true;
        self.version += 1;
    }

    /// 对方缺的：它有 `from`。
    pub fn changes(&self, from: &Have) -> Changes {
        let later = |(replica, times): (&u64, &BTreeSet<(u64, Box<str>)>)| {
            let after = (from.upto.get(*replica) + 1, Box::default());
            times.range(after..).map(|(_, id)| id.clone()).collect::<Vec<_>>()
        };
        // 一样东西几个号都动过时会出现几次
        let ids: BTreeSet<Box<str>> = self.by_time.iter().flat_map(later).collect();
        let items = ids.iter().filter_map(|id| self.items.get(id));
        let mut items: Vec<_> = items.filter(|item| !from.covers(&item.id, &item.log)).cloned().collect();
        items.sort_unstable_by(|a, b| a.order(b));
        let meta = (!from.covers("", &self.meta.log)).then(|| self.meta.clone());
        Changes {
            board: self.id.clone(),
            from: from.clone(),
            to: self.have.clone(),
            updated: self.meta.updated,
            meta,
            items,
        }
    }

    /// 合进别的设备送来的改动。读不出来的整段不收，内容不动。`epoch` 只在说不清要换的时候用。
    pub fn merge(&mut self, changes: &Changes, clock: &mut Clock, epoch: String) -> Result<Merged, String> {
        if changes.board != self.id {
            return Err("不是这块白板的".into());
        }
        let mut merged = Merged::default();
        let mut staged = Vec::new();
        for theirs in &changes.items {
            match self.items.get(&theirs.id) {
                None => staged.push((None, theirs.clone())),
                Some(mine) => {
                    let mut item = (**mine).clone();
                    if item.join(theirs)? {
                        staged.push((Some(mine.clone()), Arc::new(item)));
                    }
                }
            }
        }
        let (mut added, mut updated, mut removed, mut tags) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
        for (before, after) in staged {
            merged.changed = true;
            match (before.filter(|item| item.alive()), after.alive()) {
                (None, true) => added.push(after.clone()),
                (Some(before), false) => removed.push(before.id.clone()),
                (Some(before), true) => {
                    merged.reset |= before.n.value != after.n.value;
                    // 网页收到 update 不动分组和锁定，要另外说
                    let mut before = (*before).clone();
                    if (&before.group.value, before.lock.value) != (&after.group.value, after.lock.value) {
                        tags.push(Tag::of(&after));
                        (before.group, before.lock) = (after.group.clone(), after.lock.clone());
                    }
                    if serde_json::to_string(&Wire(&before)).ok() != serde_json::to_string(&Wire(&after)).ok() {
                        updated.push(after.clone());
                    }
                }
                (None, false) => {}
            }
            self.keep(after);
        }
        let shown = self.named();
        if let Some(meta) = &changes.meta {
            let joined = self.meta.join(meta);
            self.unsaved.meta |= joined;
            merged.changed |= joined;
            self.latest = self.latest.max(self.meta.log.latest());
        }
        if changes.updated > self.meta.updated {
            self.meta.updated = changes.updated;
            merged.changed = true;
        }
        let logs = changes.items.iter().map(|item| (&*item.id, &item.log));
        let logs = logs.chain(changes.meta.iter().map(|meta| ("", &meta.log)));
        let noted = self.have.receive(&changes.from, &changes.to, logs);
        clock.observe(self.latest());
        if merged.changed || noted {
            self.version += 1;
        }
        if merged.reset {
            self.reset(epoch);
            return Ok(merged);
        }
        if self.named() != shown {
            let now = self.meta.json(&self.id);
            merged.ops.push(self.record("meta", Some(("meta", now))));
        }
        if !removed.is_empty() {
            merged.ops.push(self.record("remove", Some(("ids", removed))));
        }
        for (kind, mut items) in [("add", added), ("update", updated)] {
            if !items.is_empty() {
                items.sort_unstable_by(|a, b| a.order(b));
                let items: Vec<&Item> = items.iter().map(|item| &**item).collect();
                merged.ops.push(self.record(kind, Some(("strokes", wires(&items)))));
            }
        }
        if !tags.is_empty() {
            merged.ops.push(self.record("tag", Some(("tags", tags))));
        }
        Ok(merged)
    }
}

fn wires<'a>(items: &[&'a Item]) -> Vec<Wire<'a>> {
    items.iter().map(|item| Wire(item)).collect()
}
