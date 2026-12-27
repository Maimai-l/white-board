//! 一块白板：内容、给网页补发用的操作历史、和别的设备合并。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet, VecDeque};
use std::sync::Arc;

use serde::{Serialize, Serializer};
use serde_json::{json, Value};

use crate::clock::{Clock, Have, Num, Stamp};
use crate::item::{is_id, mask, slide, Body, Chains, Draft, Item, PageBody, Tag, Wire};
use crate::meta::Meta;
use crate::pages::{self, Added, Layout};
use crate::things::{completed, slid, Rest};
use crate::wire::Changes;
use crate::words::fingerprint;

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
    pages: bool,
    cids: Vec<Box<str>>,
}

/// 上次存盘以来的全部改动，接在文件后面的一段（disk.rs）。
pub struct Segment {
    pub changes: Changes,
    pub cids: Vec<Box<str>>,
    pub alive: bool,
    /// 名字、页这些变了的话，现在整份的样子：列白板时只看它
    pub meta: Option<Value>,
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
    /// 盘上的文件里写着有的
    stored: Have,
    have: Have,
    /// 文档板每一页在哪里；别的板没有
    layout: Option<Layout>,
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

fn plain(chains: &Chains) -> Vec<Vec<f64>> {
    chains.iter().map(|one| one.iter().map(|n| n.0).collect()).collect()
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

#[path = "board/foreign.rs"]
pub mod foreign;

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
            stored: Have::default(),
            layout: None,
            next_n: 0,
            history: VecDeque::new(),
            history_bytes: 0,
        };
        board.version = 1;
        board.arrange();
        board
    }

    /// 放上插入的页：每张接在原件的第几页后面、多大。编号由 `at` 算，同一个文件在几台上导入是同样几页。
    pub fn with_pages(mut self, added: Vec<(Option<usize>, (f64, f64))>, at: Stamp) -> Board {
        self.add_pages(added, at);
        self.arrange();
        self
    }

    fn add_pages(&mut self, added: Vec<(Option<usize>, (f64, f64))>, at: Stamp) {
        let mut last: Option<(Option<usize>, Box<str>)> = None;
        for (index, (base, (width, height))) in added.into_iter().enumerate() {
            let id: Box<str> = format!("page.{:x}.{:x}.{index}", at.time, at.replica).into();
            let after = match last {
                Some((same, before)) if same == base => before,
                _ => base.map_or_else(Box::default, pages::original),
            };
            self.keep(Arc::new(Item::page(&id, PageBody { after, width: Num(width), height: Num(height) }, at)));
            last = Some((base, id));
        }
    }

    /// 重新排每一页的位置，返回有没有变。
    ///
    /// 删掉的一页上，有删的人没见过的改动：页还在，写的也在。
    fn arrange(&mut self) -> bool {
        let pages = self.items.values().filter(|item| item.is_page() && !item.alive());
        let gone: HashMap<&str, &Item> = pages.map(|page| (&*page.id, &**page)).collect();
        let mut back = HashSet::new();
        for item in self.items.values().filter(|item| !gone.is_empty() && !item.is_page()) {
            if gone.get(item.on()).is_some_and(|page| item.alive() || !page.seen.covers(&item.edits)) {
                back.insert(item.on());
            }
        }
        let layout = self.laid_out(|page| page.alive() || back.contains(&*page.id));
        let changed = self.layout != layout;
        self.unsaved.pages |= changed; // 文件头里的元数据带着所有的页
        self.layout = layout;
        changed
    }

    /// 看得见的插入页是这几张时的版面；不是文档板返回 None。
    fn laid_out(&self, visible: impl Fn(&Item) -> bool) -> Option<Layout> {
        let base = pages::base(&self.meta.json(&self.id))?;
        let added = self.items.values().filter_map(|item| {
            let Body::Page(page) = &item.body else { return None };
            Some(Added {
                id: &item.id,
                after: &page.value.after,
                size: (page.value.width.0, page.value.height.0),
                at: page.at,
                visible: visible(item),
            })
        });
        Some(Layout::new(&base, added.collect()))
    }

    pub fn layout(&self) -> Option<&Layout> {
        self.layout.as_ref()
    }

    /// 网页是照 `name` 这份以前的版面写的（[`Layout::name`]）。就是现在这份、或者认不出，返回 None。
    fn old_layout(&self, name: &str) -> Option<Layout> {
        if self.layout.as_ref()?.name() == name {
            return None;
        }
        let tags = name.as_bytes().chunks(8).map(std::str::from_utf8).collect::<Result<HashSet<_>, _>>().ok()?;
        let old = self.laid_out(|page| tags.contains(&*pages::tag(&page.id)))?;
        if old.name() != name {
            eprintln!("old_layout：{} 上没有 {name} 这份版面，照现在的收下", self.id);
            return None;
        }
        Some(old)
    }

    /// 它那一页的位置。
    pub fn shift(&self, item: &Item) -> (i64, i64) {
        self.layout.as_ref().map_or((0, 0), |layout| layout.shift(item.on()))
    }

    /// 一样东西现在的样子；没有、删掉了、是页的返回 None。
    pub fn stroke(&self, id: &str) -> Option<Value> {
        let item = self.items.get(id).filter(|item| item.alive() && !item.is_page())?;
        serde_json::to_value(self.wire(item)).ok()
    }

    pub fn knows(&self, cid: &str) -> bool {
        self.cids.known.contains(cid)
    }

    /// 记下一个编号，它的内容已经在别的操作里做过了。
    pub fn cover(&mut self, cid: &str) {
        if !cid.is_empty() && !self.knows(cid) {
            self.cids.add(cid);
            self.unsaved.cids.push(cid.into());
            self.version += 1;
        }
    }

    /// 收过的操作编号，旧的在前。
    pub fn cids(&self) -> impl ExactSizeIterator<Item = &Box<str>> {
        self.cids.iter()
    }

    /// 文字框里现在的字；不是文字框、删掉了的返回 None。
    pub fn words(&self, id: &str) -> Option<Arc<str>> {
        match &self.items.get(id).filter(|item| item.alive())?.body {
            Body::Text(text) => Some(text.words.plain.clone()),
            _ => None,
        }
    }

    /// 文字框。
    pub fn boxes(&self) -> Vec<&str> {
        let text = |item: &&Arc<Item>| matches!(item.body, Body::Text(_));
        self.shown().into_iter().filter(text).map(|item| &*item.id).collect()
    }

    pub fn wire<'a>(&self, item: &'a Item) -> Wire<'a> {
        Wire(item, self.shift(item))
    }

    fn wires<'a>(&self, items: &[&'a Item]) -> Vec<Wire<'a>> {
        items.iter().map(|item| self.wire(item)).collect()
    }

    /// 给网页看的元数据，插入的页也在里面。
    pub fn shown_meta(&self) -> Value {
        let mut meta = self.meta.json(&self.id);
        self.layout.iter().for_each(|layout| layout.show(&mut meta));
        meta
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
        board.arrange();
        board.unsaved = Unsaved::default();
        board.stored = board.have.clone();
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
        self.have.join(&changes.to);
        for item in changes.items {
            self.keep(item);
        }
        self.arrange();
        self.unsaved = Unsaved::default();
        self.stored = self.have.clone();
        Some(())
    }

    /// 取走还没存的。没存成时别放回来，整块重写（`changes(空)` 什么都有）。
    pub fn take_unsaved(&mut self) -> Segment {
        let unsaved = std::mem::take(&mut self.unsaved);
        let items = unsaved.items.iter().filter_map(|id| self.items.get(id).cloned()).collect();
        let meta = (unsaved.meta || unsaved.pages).then(|| self.shown_meta());
        let changes = Changes {
            board: self.id.clone(),
            from: Have::default(),
            to: self.have.since(&std::mem::replace(&mut self.stored, self.have.clone())),
            updated: self.meta.updated,
            meta: unsaved.meta.then(|| self.meta.clone()),
            items,
        };
        Segment { changes, cids: unsaved.cids, alive: self.alive(), meta }
    }

    pub(crate) fn keep(&mut self, item: Arc<Item>) {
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
        let mut meta = self.shown_meta();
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

    /// 看得见的，从下往上。页不算。
    pub fn shown(&self) -> Vec<&Arc<Item>> {
        let mut shown: Vec<_> = self.items.values().filter(|item| item.alive() && !item.is_page()).collect();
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
        // 删掉的页因为别人写过又回来了，现在本机也在上面写或擦：算本机把它要回来了，写的都挪走以后页还在
        let gone = |item: &Item| self.items.get(item.on()).filter(|page| page.is_page() && !page.alive()).cloned();
        let back: BTreeMap<Box<str>, _> =
            staged.values().filter_map(gone).map(|page| (page.id.clone(), page)).collect();
        for page in back.into_values() {
            let mut page = (*page).clone();
            page.revive(at);
            self.keep(Arc::new(page));
        }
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
    /// 操作里的 `layout` 是网页照着写的那份版面的名字（快照里给的）。之后别人插过页、删过页的，照旧版面认出写在
    /// 哪一页的哪里，不会落到别的页上；那一页已经删了的，页回来。
    ///
    /// 一条操作可能记成两条（改了几笔，又有几笔从删除里回来），回执里是后一条。
    pub fn apply(&mut self, cid: &str, op: &Value, before: &Value, clock: &mut Clock, now_ms: u64) -> Receipt {
        let seq = self.seq;
        if self.cids.known.contains(cid) {
            return Receipt::Unchanged { seq };
        }
        let at = clock.tick(now_ms);
        let old = op.get("layout").and_then(Value::as_str).and_then(|name| self.old_layout(name));
        match self.perform(op, before, old.as_ref(), at, now_ms as f64 / 1000.0) {
            Err(reason) => Receipt::Rejected { seq, reason },
            Ok(done) => {
                // 写在已经删掉的一页上，那一页回来了：版面变了，和插页一样要重取整块
                if old.is_some() && self.arrange() {
                    let stamp = [at.time.to_le_bytes(), at.replica.to_le_bytes()].concat();
                    self.reset(format!("{:012x}", fingerprint(stamp) & 0xffff_ffff_ffff));
                }
                self.cover(cid);
                done.map_or(Receipt::Unchanged { seq }, |op| Receipt::Applied { seq: self.seq, op })
            }
        }
    }

    /// 校验收到的一笔。旧页面不认识的种类，缺的字段照现在这份补。
    fn received(&self, raw: &Value, back: bool, old: Option<&Layout>) -> Option<Draft> {
        let known = raw.get("id").and_then(Value::as_str).and_then(|id| self.items.get(id));
        let known = known.and_then(|item| match &item.body {
            Body::Thing(thing) => {
                let rest = thing.rest.value.clone();
                let shift = old.map_or_else(|| self.shift(item), |old| old.shift(item.on()));
                Some(Rest { own: slid(&rest.own, shift).into(), ..rest })
            }
            _ => None,
        });
        let whole = completed(raw, known.as_ref(), back)?;
        Draft::parse(&whole, false)
    }

    fn perform(
        &mut self,
        op: &Value,
        before: &Value,
        was: Option<&Layout>,
        at: Stamp,
        now: f64,
    ) -> Result<Option<Arc<str>>, &'static str> {
        const INVALID: &str = "invalid";
        let list = |key: &str| op.get(key).and_then(Value::as_array).ok_or(INVALID);
        let drafts = |back: bool| {
            let drafts = list("strokes")?.iter().map(|raw| self.received(raw, back, was)).collect::<Option<Vec<_>>>();
            let page = |draft: &Draft| self.items.get(&draft.id).is_some_and(|item| item.is_page());
            drafts.filter(|drafts| !drafts.is_empty() && !drafts.iter().any(page)).ok_or(INVALID)
        };
        let mut staged = Staged::new();
        // 这条操作里前面改过的，接着那一份改
        let current = |board: &Board, staged: &Staged, id: &str| {
            staged
                .get(id)
                .cloned()
                .or_else(|| board.items.get(id).filter(|item| !item.is_page()).map(|item| (**item).clone()))
        };
        let seen = |id: &str| {
            before
                .get(id)
                .filter(|raw| !raw.is_null())
                .and_then(|raw| self.received(raw, false, was))
                .map(Draft::unmarked)
        };
        let kind = op.get("op").and_then(Value::as_str).ok_or(INVALID)?;
        match kind {
            "add" | "restore" => {
                let keep_order = kind == "restore";
                let mut next = self.next_n;
                for draft in drafts(keep_order)? {
                    let wanted = draft.n.filter(|_| keep_order);
                    let old = current(self, &staged, &draft.id);
                    let like = old.as_ref().and_then(Item::draft);
                    let draft = draft.placed(was.or(self.layout()), like.as_ref()).ok_or(INVALID)?;
                    let item = match old {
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
                let body = Some(("strokes", self.wires(&shown)));
                self.finish("add", shown.is_empty(), at, now, staged.clone(), body)
            }
            "update" | "splice" => {
                let mut back = Staged::new();
                if kind == "update" {
                    for mut draft in drafts(false)?.into_iter().map(Draft::unmarked) {
                        let Some(mut item) = current(self, &staged, &draft.id) else { continue };
                        let shown = item.draft().ok_or(INVALID)?;
                        let before = seen(&draft.id);
                        // 和他看到的一样（改了又撤销）：等于没改，别人后来改的留着
                        if before.as_ref() == Some(&draft) {
                            continue;
                        }
                        let before = before.and_then(|before| before.placed(was.or(self.layout()), Some(&shown)));
                        draft = draft.placed(was.or(self.layout()), before.as_ref().or(Some(&shown))).ok_or(INVALID)?;
                        // 改的人不知道它被删了：留下，带着这次改的
                        let gone = !item.alive();
                        if gone && before.is_none() {
                            continue;
                        }
                        if let Some(before) = before {
                            draft = draft.rebase(&before, &shown).ok_or(INVALID)?;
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
                    let body = Some(("strokes", self.wires(&shown)));
                    done = self.finish(kind, false, at, now, some.clone(), body);
                }
                done
            }
            "remove" | "clear" => {
                let ids: Vec<Box<str>> = if kind == "clear" {
                    self.shown().iter().map(|item| item.id.clone()).collect()
                } else {
                    let read = |raw: &Value| raw.as_str().filter(|id| is_id(id)).map(Box::from);
                    list("ids")?.iter().map(read).collect::<Option<_>>().ok_or(INVALID)?
                };
                let mut gone = Vec::new();
                for id in ids {
                    if let Some(mut item) = current(self, &staged, &id).filter(Item::alive) {
                        // 删的人没见过别人后来改的：留下
                        let shown = item.draft().ok_or(INVALID)?;
                        let before = seen(&id).and_then(|before| before.placed(was.or(self.layout()), Some(&shown)));
                        if before.is_some_and(|before| before != shown) {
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
                    let mut chains = mask(raw.get("m"), false).ok_or(INVALID)?;
                    let shown = plain(&chains);
                    if let Some(mut item) = current(self, &staged, id).filter(Item::alive) {
                        // 写的人看到它的时候，它不在现在这一页上：照哪里擦的说不清，不擦
                        if was.is_some_and(|was| !was.has(item.on())) {
                            continue;
                        }
                        let (now_x, now_y) = self.shift(&item);
                        let (x, y) = was.map_or((now_x, now_y), |was| was.shift(item.on()));
                        slide(&mut chains, (-x, -y));
                        if item.set_mask(at, chains.clone()) {
                            staged.insert(item.id.clone(), item);
                            let shown = if (x, y) == (now_x, now_y) {
                                shown
                            } else {
                                slide(&mut chains, (now_x, now_y));
                                plain(&chains)
                            };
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
                let changed = self.patch(op.get("meta").ok_or(INVALID)?, at).ok_or(INVALID)?;
                self.unsaved.meta |= changed;
                let shown = self.shown_meta();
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

    /// 文档板的页只由 [`Board::edit_pages`] 和 [`Board::replace`] 改：从这里改，别人插入的页就没了。
    fn patch(&mut self, patch: &Value, at: Stamp) -> Option<bool> {
        let pages = patch.get("layers").or_else(|| patch.get("data")?.get("doc"));
        (self.layout.is_none() || pages.is_none()).then(|| self.meta.patch(patch, at))?
    }

    /// 插入一页和第 `index` 页一样大的空白（`insert-before`、`insert-after`），或者把这一页空白连同上面的笔迹删掉
    /// （`delete`）。做不了返回 None。
    pub fn edit_pages(
        &mut self,
        action: &str,
        index: usize,
        epoch: String,
        clock: &mut Clock,
        now_ms: u64,
    ) -> Option<()> {
        let spots = &self.layout.as_ref()?.spots;
        let spot = spots.get(index)?.clone();
        let at = clock.tick(now_ms);
        match action {
            "insert-before" | "insert-after" if spots.len() < pages::MAX_PAGES => {
                let above = if action == "insert-after" { Some(index) } else { index.checked_sub(1) };
                let after = above.map_or_else(Box::default, |index| spots[index].id.clone());
                let body = PageBody { after, width: Num(spot.size.0), height: Num(spot.size.1) };
                self.keep(Arc::new(Item::page(&format!("page.{:x}.{:x}", at.time, at.replica), body, at)));
            }
            "delete" if spot.base.is_none() => {
                self.drop_page(&spot.id, at)?;
            }
            _ => return None,
        }
        self.settle(at, Some(now_ms as f64 / 1000.0));
        self.arrange();
        self.reset(epoch);
        Some(())
    }

    /// 删掉插入的一页，连同上面的笔迹。
    fn drop_page(&mut self, id: &str, at: Stamp) -> Option<()> {
        let mut known = self.have.upto.clone();
        let on: Vec<_> = self.items.values().filter(|item| item.on() == id).cloned().collect();
        for item in on {
            known.join(&item.edits);
            if item.alive() {
                let mut item = (*item).clone();
                item.remove(at);
                self.keep(Arc::new(item));
            }
        }
        let mut page = (**self.items.get(id)?).clone();
        page.remove_page(at, &known);
        self.keep(Arc::new(page));
        Some(())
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
        if !self.patch(patch, at)? {
            return Some(None);
        }
        self.unsaved.meta = true;
        // 改名、归档不改「最近改过」的时间
        self.settle(at, None);
        let shown = self.shown_meta();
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
        let same = pages::outline(&self.shown_meta()) == pages::outline(meta);
        let mut spec = meta.clone();
        let added = pages::split(&mut spec);
        let next_meta = Meta::create(&spec, at, now)?;
        let drafts = strokes.iter().map(|raw| Draft::parse(raw, false)).collect::<Option<Vec<_>>>()?;
        let mut next = self.clone();
        next.meta.become_like(&next_meta, at);
        if !same {
            let old: Vec<_> = next.items.values().filter(|item| item.is_page() && item.alive()).cloned().collect();
            for page in old {
                next.drop_page(&page.id, at)?;
            }
            next.add_pages(added, at);
        }
        next.arrange();
        next.fill(drafts, at, now, same)?;
        next.unsaved.meta = true;
        next.arrange();
        next.reset(epoch);
        *self = next;
        Some(())
    }

    /// 内容换成 `drafts` 这些。`same`：页没有变过。
    fn fill(&mut self, drafts: Vec<Draft>, at: Stamp, now: f64, same: bool) -> Option<()> {
        let mut staged = Staged::new();
        for (index, draft) in drafts.into_iter().enumerate() {
            let n = draft.n.unwrap_or(index as i64);
            let old = self.items.get(&draft.id);
            let like = old.filter(|_| same).and_then(|old| old.draft());
            let draft = draft.placed(self.layout(), like.as_ref())?;
            let item = match old {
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
        for item in self.shown() {
            if !staged.contains_key(&item.id) {
                let mut item = (**item).clone();
                item.remove(at);
                staged.insert(item.id.clone(), item);
            }
        }
        self.commit(at, staged, now);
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
            if after.is_page() {
                self.keep(after);
                continue;
            }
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
                    if serde_json::to_string(&self.wire(&before)).ok() != serde_json::to_string(&self.wire(&after)).ok()
                    {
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
        merged.reset |= merged.changed && self.arrange();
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
            let now = self.shown_meta();
            merged.ops.push(self.record("meta", Some(("meta", now))));
        }
        if !removed.is_empty() {
            merged.ops.push(self.record("remove", Some(("ids", removed))));
        }
        for (kind, mut items) in [("add", added), ("update", updated)] {
            if !items.is_empty() {
                items.sort_unstable_by(|a, b| a.order(b));
                let items: Vec<&Item> = items.iter().map(|item| &**item).collect();
                let items = self.wires(&items);
                merged.ops.push(self.record(kind, Some(("strokes", items))));
            }
        }
        if !tags.is_empty() {
            merged.ops.push(self.record("tag", Some(("tags", tags))));
        }
        Ok(merged)
    }
}
