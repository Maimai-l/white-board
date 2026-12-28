//! 一个目录里的全部白板：打开、应用、存盘、合并、事件。接口对着 docs/backlog/034-decoupling.md 的同步内核接缝。
//!
//! 只传值：进出的都是 JSON 文本或字节。这里不开线程、不看时钟以外的东西，什么时候存盘由调用方定
//! （`flush` 可以在别的线程里调，写盘时不挡 `apply`）。

use std::collections::{BTreeMap, HashMap};
use std::fs::{self, File, TryLockError};
use std::hash::{BuildHasher, Hasher};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard};

use serde::{Serialize, Serializer};
use serde_json::{json, Value};

use crate::board::{Board, Merged, Receipt, Segment};
use crate::clock::{Clock, Have};
use crate::disk::{self, Listing, Place};
use crate::meta::Meta;
use crate::pages;
use crate::things::parse_json;
use crate::wbz;
use crate::wire::{unpack, Changes, Reader, Writer};
use crate::words;

const SUFFIX: &str = "wbk";

/// 给出现在的毫秒数。测试里换成会乱走的钟。
pub type Now = Arc<dyn Fn() -> u64 + Send + Sync>;

/// 一件事：`changed` 带操作，`saved` 带存到的 seq，`failed` 带原因，`reset` 要重取整块。
#[derive(Clone, Debug, PartialEq)]
pub enum Event {
    Changed(Box<str>, Arc<str>),
    Saved(Box<str>, u64),
    Failed(Box<str>, String),
    Reset(Box<str>),
}

struct Slot {
    board: Board,
    /// 盘上的是哪个 version
    saved: u64,
    /// 接着写的地方；没有就整块重写
    place: Option<Place>,
}

/// 要写的：整块，或者接上一段。
enum Job {
    Whole(Box<Board>),
    Part(Place, Box<Segment>),
}

#[derive(Default)]
struct State {
    clock: Option<Clock>,
    open: HashMap<Box<str>, Slot>,
    /// 没打开过的，包括删掉的：只读了文件头
    listed: BTreeMap<Box<str>, Listing>,
    /// 读不全的：不改、不写
    locked: HashMap<Box<str>, Value>,
    events: Vec<Event>,
}

impl State {
    /// 每块读得出的白板有了哪些改动，按编号排。
    fn haves(&self) -> BTreeMap<&str, &Have> {
        let listed = self.listed.iter().filter(|(id, _)| !self.locked.contains_key(*id));
        let mut out: BTreeMap<_, _> = listed.map(|(id, listing)| (&**id, &listing.have)).collect();
        out.extend(self.open.iter().map(|(id, slot)| (&**id, slot.board.have())));
        out
    }
}

pub struct Kernel {
    root: PathBuf,
    now: Now,
    state: Mutex<State>,
    /// 一次只有一个在写盘，先写的不会盖掉后写的
    writing: Mutex<()>,
    _lock: File,
}

/// 打开的白板现在的样子，写成 JSON：`{"meta", "strokes", "seq", "epoch", "layout", "locked"}`。
struct Snapshot<'a>(&'a Board);

impl Serialize for Snapshot<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let mut map = to.serialize_map(Some(6))?;
        map.serialize_entry("meta", &self.0.shown_meta())?;
        map.serialize_entry("strokes", &self.0.shown().into_iter().map(|item| self.0.wire(item)).collect::<Vec<_>>())?;
        map.serialize_entry("seq", &self.0.seq)?;
        map.serialize_entry("epoch", &*self.0.epoch)?;
        map.serialize_entry("layout", &self.0.layout().map_or_else(String::new, |layout| layout.name()))?;
        map.serialize_entry("locked", &Value::Null)?;
        map.end()
    }
}

pub fn snapshot_json(board: &Board) -> String {
    serde_json::to_string(&Snapshot(board)).expect("都是能写成 JSON 的值")
}

fn system_now() -> u64 {
    std::time::UNIX_EPOCH.elapsed().map_or(0, |since| since.as_millis() as u64)
}

/// 这台设备的钟。
pub fn clock() -> Now {
    Arc::new(system_now)
}

/// 随机的号。标准库的散列种子来自系统的随机数；`salt` 让同一进程里的几个也不同。
pub(crate) fn random(salt: u64) -> u64 {
    let mut hasher = std::collections::hash_map::RandomState::new().build_hasher();
    hasher.write_u64(salt);
    (hasher.finish() >> 1).max(1)
}

/// 新的 epoch、白板编号：12 位十六进制。
pub fn new_id() -> String {
    format!("{:012x}", random(system_now()) & 0xffff_ffff_ffff)
}

pub fn is_board_id(id: &str) -> bool {
    (1..=64).contains(&id.len()) && id.bytes().all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
}

pub(crate) fn read_file(path: &Path) -> Result<(Board, Option<Place>), Value> {
    let blob = fs::read(path).map_err(|exc| disk::unreadable(&exc))?;
    disk::read(&blob, new_id())
}

impl Kernel {
    pub fn open(root: &Path) -> Result<Kernel, String> {
        Self::with(root, clock(), random(1))
    }

    pub fn with(root: &Path, now: Now, replica: u64) -> Result<Kernel, String> {
        let failed = |exc: io::Error| format!("打不开白板库：{exc}");
        fs::create_dir_all(root.join("boards")).map_err(failed)?;
        let lock = File::create(root.join("kernel.lock")).map_err(failed)?;
        match lock.try_lock() {
            Ok(()) => {}
            Err(TryLockError::WouldBlock) => return Err("另一个程序正开着这个白板库".into()),
            Err(TryLockError::Error(exc)) => return Err(failed(exc)),
        }
        let mut state = State { clock: Some(Clock::new(replica)), ..State::default() };
        for entry in fs::read_dir(root.join("boards")).map_err(failed)? {
            let path = entry.map_err(failed)?.path();
            let id = path.file_stem().and_then(|stem| stem.to_str()).unwrap_or_default();
            if path.extension().is_none_or(|one| one != SUFFIX) || !is_board_id(id) {
                continue;
            }
            let read = File::open(&path).map_err(|exc| disk::unreadable(&exc));
            let listing = read.and_then(|mut file| disk::listing(&mut file)).unwrap_or_else(|problem| {
                state.locked.insert(id.into(), problem);
                Listing { meta: Meta::blank().json(id), alive: true, have: Have::default() }
            });
            state.listed.insert(id.into(), listing);
        }
        Ok(Kernel { root: root.into(), now, state: Mutex::new(state), writing: Mutex::new(()), _lock: lock })
    }

    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn path(&self, id: &str) -> PathBuf {
        self.root.join("boards").join(format!("{id}.{SUFFIX}"))
    }

    /// 载入内存。列表里没有、或者读不全的返回 None。
    fn load<'a>(&self, state: &'a mut State, id: &str) -> Option<&'a mut Slot> {
        if !state.open.contains_key(id) && state.locked.contains_key(id) {
            return None;
        }
        if !state.open.contains_key(id) {
            let path = self.path(id);
            if !is_board_id(id) || !path.exists() {
                return None;
            }
            match read_file(&path) {
                Ok((board, place)) => {
                    state.clock.as_mut()?.observe(board.latest());
                    state.open.insert(id.into(), Slot { saved: board.version, board, place });
                }
                Err(problem) => {
                    state.locked.insert(id.into(), problem);
                    return None;
                }
            }
        }
        state.open.get_mut(id)
    }

    fn insert(&self, state: &mut State, board: Board) {
        state.open.insert(board.id.clone(), Slot { board, saved: 0, place: None });
    }

    /// 打开一块；没有时按 `create` 新建，没给 `create` 返回 None。
    pub fn open_board(&self, id: &str, create: Option<&Value>) -> Result<Option<String>, String> {
        if let Some(found) = self.snapshot(id) {
            return Ok(Some(found));
        }
        let Some(spec) = create else { return Ok(None) };
        let state = &mut *self.state();
        if !is_board_id(id) || state.open.contains_key(id) || self.path(id).exists() {
            return Err("白板的 id 不合法，或者是删掉的那块".into());
        }
        let ms = (self.now)();
        let at = state.clock.as_mut().ok_or("没有时钟")?.tick(ms);
        let mut spec = spec.clone();
        let added = pages::split(&mut spec);
        let meta = Meta::create(&spec, at, ms as f64 / 1000.0).ok_or("新建的内容不合法")?;
        let board = Board::new(id, new_id(), meta).with_pages(added, at);
        let shown = snapshot_json(&board);
        self.insert(state, board);
        Ok(Some(shown))
    }

    pub fn snapshot(&self, id: &str) -> Option<String> {
        let state = &mut *self.state();
        if let Some(slot) = self.load(state, id) {
            return slot.board.alive().then(|| snapshot_json(&slot.board));
        }
        let problem = state.locked.get(id)?;
        let meta = &state.listed.get(id)?.meta;
        Some(json!({"meta": meta, "strokes": [], "seq": 0, "epoch": "locked", "locked": problem}).to_string())
    }

    /// 除了内容，[`Kernel::snapshot`] 里别的都有。
    pub fn heading(&self, id: &str) -> Option<Value> {
        let state = &mut *self.state();
        if let Some(slot) = self.load(state, id) {
            let board = &slot.board;
            let layout = board.layout().map_or_else(String::new, |layout| layout.name());
            return board.alive().then(|| {
                json!({"meta": board.shown_meta(), "seq": board.seq, "epoch": &*board.epoch, "layout": layout,
                    "locked": null})
            });
        }
        let problem = state.locked.get(id)?;
        let meta = &state.listed.get(id)?.meta;
        Some(json!({"meta": meta, "seq": 0, "epoch": "locked", "layout": "", "locked": problem}))
    }

    /// 这几样现在的样子，没有的不在里面。
    pub fn strokes(&self, id: &str, ids: &[&str]) -> HashMap<String, Value> {
        let state = &mut *self.state();
        let Some(slot) = self.load(state, id) else { return HashMap::new() };
        ids.iter().filter_map(|one| Some(((*one).to_owned(), slot.board.stroke(one)?))).collect()
    }

    /// 打开着的白板里，有没有哪一块收过这个编号的操作。
    pub fn knows(&self, cid: &str) -> bool {
        self.state().open.values().any(|slot| slot.board.knows(cid))
    }

    /// 这几个编号的操作已经并进别的操作里做过了，再来不做。
    pub fn covers(&self, id: &str, cids: &[&str]) {
        if let Some(slot) = self.load(&mut self.state(), id) {
            cids.iter().for_each(|cid| slot.board.cover(cid));
        }
    }

    /// `before` 见 [`Board::apply`]，没有就是空的。
    pub fn apply(&self, id: &str, cid: &str, op: &str, before: &str) -> Receipt {
        let state = &mut *self.state();
        if self.load(state, id).is_none_or(|slot| !slot.board.alive()) {
            let reason = if state.locked.contains_key(id) { "locked" } else { "missing" };
            return Receipt::Rejected { seq: 0, reason };
        }
        let (Some(slot), Some(clock)) = (state.open.get_mut(id), state.clock.as_mut()) else {
            return Receipt::Rejected { seq: 0, reason: "missing" };
        };
        let seq = slot.board.seq;
        let before = if before.is_empty() { Ok(Value::Null) } else { parse_json(before) };
        let (Ok(op), Ok(before)) = (parse_json(op), before) else {
            return Receipt::Rejected { seq, reason: "invalid" };
        };
        let epoch = slot.board.epoch.clone();
        let receipt = slot.board.apply(cid, &op, &before, clock, (self.now)());
        if slot.board.epoch != epoch {
            state.events.push(Event::Reset(id.into()));
        }
        let done = slot.board.recent(seq).cloned();
        state.events.extend(done.map(|op| Event::Changed(id.into(), op)));
        receipt
    }

    pub fn ops_since(&self, id: &str, epoch: &str, seq: u64) -> Option<Vec<Arc<str>>> {
        self.load(&mut self.state(), id)?.board.ops_since(epoch, seq)
    }

    pub fn boards(&self) -> Value {
        let state = &*self.state();
        let alive = state.listed.iter().filter(|(_, listing)| listing.alive);
        let mut out: BTreeMap<&str, Value> = alive.map(|(id, listing)| (&**id, listing.meta.clone())).collect();
        for (id, slot) in &state.open {
            out.remove(&**id);
            if slot.board.alive() {
                out.insert(id, slot.board.shown_meta());
            }
        }
        json!(out)
    }

    pub fn edit_meta(&self, id: &str, patch: &Value, quiet: bool) -> Option<Value> {
        let state = &mut *self.state();
        self.load(state, id).filter(|slot| slot.board.alive())?;
        let slot = state.open.get_mut(id)?;
        let op = slot.board.edit_meta(patch, quiet, state.clock.as_mut()?, (self.now)())?;
        state.events.extend(op.map(|op| Event::Changed(id.into(), op)));
        Some(slot.board.shown_meta())
    }

    pub fn replace(&self, id: &str, meta: &Value, strokes: &[Value]) -> Option<Value> {
        let state = &mut *self.state();
        self.load(state, id).filter(|slot| slot.board.alive())?;
        let slot = state.open.get_mut(id)?;
        slot.board.replace(meta, strokes, new_id(), state.clock.as_mut()?, (self.now)())?;
        Some(slot.board.shown_meta())
    }

    /// 文档板插入、删除一页空白，见 [`Board::edit_pages`]。之后网页要重取整块。
    pub fn edit_pages(&self, id: &str, action: &str, index: usize) -> Option<Value> {
        let state = &mut *self.state();
        self.load(state, id).filter(|slot| slot.board.alive())?;
        let slot = state.open.get_mut(id)?;
        slot.board.edit_pages(action, index, new_id(), state.clock.as_mut()?, (self.now)())?;
        Some(slot.board.shown_meta())
    }

    /// 删整块。别的设备在不知道的情况下写过，同步之后它会回来。
    pub fn delete(&self, id: &str) -> bool {
        let state = &mut *self.state();
        if self.load(state, id).is_none_or(|slot| !slot.board.alive()) {
            return false;
        }
        let (Some(slot), Some(clock)) = (state.open.get_mut(id), state.clock.as_mut()) else { return false };
        slot.board.delete(clock, (self.now)());
        true
    }

    /// 把没存的都存下去，返回没存上的和原因。
    pub fn flush(&self) -> BTreeMap<Box<str>, String> {
        let _writing = self.writing.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        // 拿着锁时只挑出要写的，编码和写盘在外面。整块复制也只是给每样东西加计数
        let jobs: Vec<_> = {
            let state = &mut *self.state();
            let dirty = state.open.values_mut().filter(|slot| slot.board.version > slot.saved);
            let job = |slot: &mut Slot| {
                let segment = slot.board.take_unsaved();
                let (id, version, seq) = (slot.board.id.clone(), slot.board.version, slot.board.seq);
                let job = match slot.place.filter(|place| !place.is_full()) {
                    Some(place) => Job::Part(place, Box::new(segment)),
                    None => Job::Whole(Box::new(slot.board.clone())),
                };
                (id, version, seq, job)
            };
            dirty.map(job).collect()
        };
        let mut failed = BTreeMap::new();
        for (id, version, seq, job) in jobs {
            let path = self.path(&id);
            let written = match job {
                Job::Part(place, segment) => disk::append(&path, place, &disk::part(&segment)),
                Job::Whole(board) => {
                    let (blob, place) = disk::whole(&board);
                    disk::write_whole(&path, &blob).map(|()| place)
                }
            };
            let state = &mut *self.state();
            // 没写成的下次整块重写：这一段已经从 board 里取走了
            let slot = state.open.get_mut(&id);
            let place = written.as_ref().ok().copied();
            if let Some(slot) = slot {
                slot.place = place;
                slot.saved = if place.is_some() { slot.saved.max(version) } else { slot.saved };
            }
            match written {
                Ok(_) => state.events.push(Event::Saved(id, seq)),
                Err(exc) => {
                    let reason = exc.kind().to_string();
                    state.events.push(Event::Failed(id.clone(), reason.clone()));
                    failed.insert(id, reason);
                }
            }
        }
        failed
    }

    /// 发生过的事，按先后；取走就没有了。
    pub fn take_events(&self) -> Vec<Event> {
        std::mem::take(&mut self.state().events)
    }

    // -------------------------------------------------------- 设备之间

    /// 每块白板（包括删掉的）有了哪些改动。发给对方，对方据此给出这边缺的。没打开过的照文件头说，不读内容。
    pub fn have(&self) -> Vec<u8> {
        let state = &*self.state();
        let mut writer = Writer::default();
        let haves = state.haves();
        writer.number(haves.len() as u64);
        for (id, have) in haves {
            writer.bytes(id.as_bytes());
            writer.have(have);
        }
        writer.finish(1)
    }

    /// 对方缺的：每块一段。`theirs` 是对方的 [`Kernel::have`]。没打开过的读出来，挑完就放掉。
    pub fn changes_for(&self, theirs: &[u8]) -> Result<Vec<Vec<u8>>, String> {
        let plain = unpack(theirs)?;
        let read = || {
            let mut reader = Reader::new(&plain)?;
            let mut haves = HashMap::new();
            for _ in 0..reader.count(1)? {
                haves.insert(reader.text()?.to_owned(), reader.have()?);
            }
            Some(haves)
        };
        let mut theirs = read().ok_or("内容不合法")?;
        let state = &mut *self.state();
        let missing = |(id, have): (&str, &Have)| {
            let theirs = theirs.remove(id).unwrap_or_default();
            (!theirs.includes(have)).then(|| (Box::from(id), theirs))
        };
        let missing: Vec<(Box<str>, Have)> = state.haves().into_iter().filter_map(missing).collect();
        let mut out = Vec::new();
        for (id, theirs) in missing {
            let changes = match state.open.get(&id) {
                Some(slot) => slot.board.changes(&theirs),
                None => match read_file(&self.path(&id)) {
                    Ok((board, _)) => board.changes(&theirs),
                    Err(problem) => {
                        state.locked.insert(id, problem);
                        continue;
                    }
                },
            };
            if !changes.is_empty() {
                out.push(changes.pack());
            }
        }
        Ok(out)
    }

    /// 合进对方送来的一段。返回这一段让网页要做的操作；事件里也有。
    pub fn merge(&self, blob: &[u8]) -> Result<Merged, String> {
        self.join(&Changes::unpack(blob)?)
    }

    /// 每块白板（包括删掉的）有了哪些改动，读不全的不在里面。
    pub(crate) fn haves(&self) -> BTreeMap<Box<str>, Have> {
        self.state().haves().into_iter().map(|(id, have)| (id.into(), have.clone())).collect()
    }

    /// 一块白板上，有 `theirs` 的那一方缺的。没有这块、读不全时返回 None。
    pub(crate) fn changes_of(&self, id: &str, theirs: &Have) -> Option<Changes> {
        Some(self.load(&mut self.state(), id)?.board.changes(theirs))
    }

    /// 收过的操作编号里，最近的几个。
    pub(crate) fn cids(&self, id: &str, most: usize) -> Vec<Box<str>> {
        let state = &mut *self.state();
        let Some(slot) = self.load(state, id) else { return Vec::new() };
        let cids = slot.board.cids();
        let early = cids.len().saturating_sub(most);
        cids.skip(early).cloned().collect()
    }

    /// 合进来的 `coming` 里，有几步这边也各自做过一遍（`twice`：文字框的编号，两边都没做之前的字，它那边的字）：
    /// 打的字只留一遍。
    pub(crate) fn join_once(&self, changes: &Changes, twice: &[(Box<str>, Arc<str>, Arc<str>)]) -> Result<(), String> {
        let state = &mut *self.state();
        let id = &changes.board;
        let once: Vec<(&str, String)> = self.load(state, id).map_or_else(Vec::new, |slot| {
            let once = |(one, base, theirs): &(Box<str>, Arc<str>, Arc<str>)| {
                words::once(base, theirs, &slot.board.words(one)?)
            };
            twice.iter().filter_map(|one| Some((&*one.0, once(one)?))).collect()
        });
        self.join_in(state, changes)?;
        let (Some(slot), Some(clock)) = (state.open.get_mut(id), state.clock.as_mut()) else { return Ok(()) };
        for (one, want) in once {
            let Some(now) = slot.board.words(one).filter(|now| **now != *want) else { continue };
            for step in words::script(&now, &want).iter().rev() {
                let op = json!({"op": "splice", "id": one, "at": step.at, "del": step.delete, "ins": step.insert});
                let seq = slot.board.seq;
                if let Receipt::Rejected { reason, .. } =
                    slot.board.apply(&new_id(), &op, &Value::Null, clock, (self.now)())
                {
                    eprintln!("Kernel::join_once：{id} 的 {one} 重复的字没有去掉：{reason}");
                }
                state.events.extend(slot.board.recent(seq).cloned().map(|op| Event::Changed(id.clone(), op)));
            }
        }
        Ok(())
    }

    /// 同 [`Kernel::merge`]，还没有打包的。
    pub(crate) fn join(&self, changes: &Changes) -> Result<Merged, String> {
        self.join_in(&mut self.state(), changes)
    }

    fn join_in(&self, state: &mut State, changes: &Changes) -> Result<Merged, String> {
        let id = changes.board.clone();
        if !is_board_id(&id) {
            return Err("白板的 id 不合法".into());
        }
        if self.load(state, &id).is_none() {
            if state.locked.contains_key(&id) {
                return Err("这块白板在这台上读不全，先不合并".into());
            }
            self.insert(state, Board::new(&id, new_id(), Meta::blank()));
        }
        let (Some(slot), Some(clock)) = (state.open.get_mut(&id), state.clock.as_mut()) else {
            return Err("白板没有载入".into());
        };
        let merged = slot.board.merge(changes, clock, new_id())?;
        state.events.extend(merged.ops.iter().map(|op| Event::Changed(id.clone(), op.clone())));
        if merged.reset {
            state.events.push(Event::Reset(id));
        }
        Ok(merged)
    }

    // -------------------------------------------------------- .wbz

    /// 导入一个 `.wbz`。同一个文件在几台上各导入一次，同步后还是一份。
    pub fn import_wbz(&self, id: &str, blob: &[u8]) -> Result<(), String> {
        let state = &mut *self.state();
        if !is_board_id(id) || state.open.contains_key(id) || self.path(id).exists() {
            return Err("已经有这块白板了".into());
        }
        let board = wbz::import(id, blob, new_id(), (self.now)())?;
        state.clock.as_mut().ok_or("没有时钟")?.observe(board.latest());
        self.insert(state, board);
        Ok(())
    }

    pub fn export_wbz(&self, id: &str) -> Option<Vec<u8>> {
        self.load(&mut self.state(), id).map(|slot| wbz::export(&slot.board))
    }

    /// 同上，用到的图片也在里面。
    pub fn export_with_pictures(&self, id: &str, read: impl Fn(&str) -> Option<Vec<u8>>) -> Option<Vec<u8>> {
        self.load(&mut self.state(), id).map(|slot| wbz::export_with_pictures(&slot.board, read))
    }
}
