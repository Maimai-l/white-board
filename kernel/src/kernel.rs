//! 一个目录里的全部白板：打开、应用、存盘、合并、事件。接口对着 docs/backlog/034-decoupling.md 的同步内核接缝。
//!
//! 只传值：进出的都是 JSON 文本或字节。这里不开线程、不看时钟以外的东西，什么时候存盘由调用方定
//! （`flush` 可以在别的线程里调，写盘时不挡 `apply`）。

use std::collections::{BTreeMap, HashMap};
use std::fs::{self, File, TryLockError};
use std::hash::{BuildHasher, Hasher};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard};

use serde::{Serialize, Serializer};
use serde_json::{json, Value};

use crate::board::{Board, Cids, Merged, Receipt};
use crate::clock::{Clock, Have};
use crate::item::Wire;
use crate::meta::Meta;
use crate::wbz;
use crate::wire::{crc, unpack, Changes, Reader, Writer};

const SUFFIX: &str = "wbk";
const MAGIC: &[u8; 4] = b"WBK1";
const VERSION: u64 = 1;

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
}

#[derive(Default)]
struct State {
    clock: Option<Clock>,
    open: HashMap<Box<str>, Slot>,
    /// 没打开过的：只读了文件头
    listed: BTreeMap<Box<str>, Value>,
    /// 读不全的：不改、不写
    locked: HashMap<Box<str>, Value>,
    events: Vec<Event>,
}

pub struct Kernel {
    root: PathBuf,
    now: Now,
    state: Mutex<State>,
    /// 一次只有一个在写盘，先写的不会盖掉后写的
    writing: Mutex<()>,
    _lock: File,
}

/// 打开的白板现在的样子，写成 JSON：`{"meta", "strokes", "seq", "epoch", "locked"}`。
struct Snapshot<'a>(&'a Board);

impl Serialize for Snapshot<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let mut map = to.serialize_map(Some(5))?;
        map.serialize_entry("meta", &self.0.meta.json(&self.0.id))?;
        map.serialize_entry("strokes", &self.0.shown().into_iter().map(|item| Wire(item)).collect::<Vec<_>>())?;
        map.serialize_entry("seq", &self.0.seq)?;
        map.serialize_entry("epoch", &*self.0.epoch)?;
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

/// 随机的号。标准库的散列种子来自系统的随机数；`salt` 让同一进程里的几个也不同。
fn random(salt: u64) -> u64 {
    let mut hasher = std::collections::hash_map::RandomState::new().build_hasher();
    hasher.write_u64(salt);
    (hasher.finish() >> 1).max(1)
}

fn new_epoch() -> String {
    format!("{:012x}", random(system_now()) & 0xffff_ffff_ffff)
}

pub fn is_board_id(id: &str) -> bool {
    (1..=64).contains(&id.len()) && id.bytes().all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
}

/// 存盘的内容：头（没打开时列表用）加上从头到现在的全部改动、做过的操作。
pub fn encode(board: &Board) -> Vec<u8> {
    let head = json!({"meta": board.meta.json(&board.id), "alive": board.alive()}).to_string();
    let mut writer = Writer::default();
    writer.number(board.cids.iter().len() as u64);
    board.cids.iter().for_each(|cid| writer.bytes(cid.as_bytes()));
    writer.changes(&board.changes(&Have::default()));
    let mut out = MAGIC.to_vec();
    crate::points::put(&mut out, VERSION);
    crate::points::put(&mut out, head.len() as u64);
    out.extend_from_slice(head.as_bytes());
    out.extend_from_slice(&crc(head.as_bytes()).to_le_bytes());
    out.extend_from_slice(&writer.finish(6));
    out
}

fn split(blob: &[u8]) -> Result<(Value, &[u8]), Value> {
    let corrupt = |detail: &str| json!({"reason": "corrupt", "detail": detail});
    let mut rest = blob.strip_prefix(MAGIC).ok_or_else(|| corrupt("不是白板文件"))?;
    let version = crate::points::get(&mut rest).ok_or_else(|| corrupt("文件头不完整"))?;
    if version > VERSION {
        return Err(json!({"reason": "newer", "version": version}));
    }
    let mut split = || {
        let length = crate::points::get(&mut rest)? as usize;
        let (head, rest) = rest.split_at_checked(length)?;
        let (sum, rest) = rest.split_first_chunk::<4>()?;
        (crc(head) == u32::from_le_bytes(*sum)).then_some((serde_json::from_slice(head).ok()?, rest))
    };
    split().ok_or_else(|| corrupt("文件头不完整"))
}

pub fn decode(blob: &[u8], epoch: String) -> Result<Board, Value> {
    let corrupt = |detail: String| json!({"reason": "corrupt", "detail": detail});
    let (_, body) = split(blob)?;
    let plain = unpack(body).map_err(corrupt)?;
    let read = || {
        let mut reader = Reader::new(&plain)?;
        let mut cids = Cids::default();
        for _ in 0..reader.count(1)? {
            cids.add(reader.text()?);
        }
        Board::load(reader.changes()?, cids, epoch)
    };
    read().ok_or_else(|| corrupt("内容不合法".into()))
}

/// 先写临时文件再换上去：断电时盘上不是旧的就是新的，写不下时不留半截。
fn write_whole(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let aside = path.with_extension("tmp");
    let write = || {
        let mut file = File::create(&aside)?;
        file.write_all(bytes)?;
        file.sync_all()?;
        fs::rename(&aside, path)?;
        // 目录也要落盘，不然断电后可能还是旧的名字
        path.parent().map_or(Ok(()), |dir| File::open(dir)?.sync_all())
    };
    write().inspect_err(|_| {
        if let Err(exc) = fs::remove_file(&aside) {
            if exc.kind() != io::ErrorKind::NotFound {
                eprintln!("write_whole：删不掉写了一半的 {}：{exc}", aside.display());
            }
        }
    })
}

impl Kernel {
    pub fn open(root: &Path) -> Result<Kernel, String> {
        Self::with(root, Arc::new(system_now), random(1))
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
            // 原型：整个读进来只用头。正式版只读前面一小段
            let head = fs::read(&path).map_err(|exc| json!({"reason": "unreadable", "detail": exc.kind().to_string()}));
            match head.and_then(|blob| split(&blob).map(|(head, _)| head)) {
                Ok(head) => {
                    if head["alive"] == true {
                        state.listed.insert(id.into(), head["meta"].clone());
                    }
                }
                Err(problem) => {
                    state.listed.insert(id.into(), Meta::blank().json(id));
                    state.locked.insert(id.into(), problem);
                }
            }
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
            let read = fs::read(&path).map_err(|exc| json!({"reason": "unreadable", "detail": exc.kind().to_string()}));
            match read.and_then(|blob| decode(&blob, new_epoch())) {
                Ok(board) => {
                    state.clock.as_mut()?.observe(board.latest());
                    state.open.insert(id.into(), Slot { saved: board.version, board });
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
        state.open.insert(board.id.clone(), Slot { board, saved: 0 });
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
        let meta = Meta::create(spec, at, ms as f64 / 1000.0).ok_or("新建的内容不合法")?;
        let board = Board::new(id, new_epoch(), meta);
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
        let meta = state.listed.get(id)?;
        Some(json!({"meta": meta, "strokes": [], "seq": 0, "epoch": "locked", "locked": problem}).to_string())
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
        let before = if before.is_empty() { Ok(Value::Null) } else { serde_json::from_str(before) };
        let (Ok(op), Ok(before)) = (serde_json::from_str::<Value>(op), before) else {
            return Receipt::Rejected { seq, reason: "invalid" };
        };
        let receipt = slot.board.apply(cid, &op, &before, clock, (self.now)());
        let done = slot.board.recent(seq).cloned();
        state.events.extend(done.map(|op| Event::Changed(id.into(), op)));
        receipt
    }

    pub fn ops_since(&self, id: &str, epoch: &str, seq: u64) -> Option<Vec<Arc<str>>> {
        self.load(&mut self.state(), id)?.board.ops_since(epoch, seq)
    }

    pub fn boards(&self) -> Value {
        let state = &*self.state();
        let mut out: BTreeMap<&str, Value> = state.listed.iter().map(|(id, meta)| (&**id, meta.clone())).collect();
        for (id, slot) in &state.open {
            out.remove(&**id);
            if slot.board.alive() {
                out.insert(id, slot.board.meta.json(id));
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
        Some(slot.board.meta.json(id))
    }

    pub fn replace(&self, id: &str, meta: &Value, strokes: &[Value]) -> Option<Value> {
        let state = &mut *self.state();
        self.load(state, id).filter(|slot| slot.board.alive())?;
        let slot = state.open.get_mut(id)?;
        slot.board.replace(meta, strokes, new_epoch(), state.clock.as_mut()?, (self.now)())?;
        Some(slot.board.meta.json(id))
    }

    /// 删整块。别的设备在不知道的情况下写过，同步之后它会回来。
    pub fn delete(&self, id: &str) -> bool {
        let state = &mut *self.state();
        if self.load(state, id).is_none_or(|slot| !slot.board.alive()) {
            return false;
        }
        let (Some(slot), Some(clock)) = (state.open.get_mut(id), state.clock.as_mut()) else { return false };
        slot.board.delete(clock, (self.now)());
        state.listed.remove(id);
        true
    }

    /// 把没存的都存下去，返回没存上的和原因。
    pub fn flush(&self) -> BTreeMap<Box<str>, String> {
        let _writing = self.writing.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        // 一样东西是一个 Arc，复制整块只是加计数，锁很快就放开
        let dirty: Vec<Board> = {
            let state = self.state();
            state.open.values().filter(|slot| slot.board.version > slot.saved).map(|slot| slot.board.clone()).collect()
        };
        let mut failed = BTreeMap::new();
        for board in dirty {
            let written = write_whole(&self.path(&board.id), &encode(&board));
            let state = &mut *self.state();
            match written {
                Ok(()) => {
                    if let Some(slot) = state.open.get_mut(&board.id) {
                        slot.saved = slot.saved.max(board.version);
                    }
                    state.events.push(Event::Saved(board.id.clone(), board.seq));
                }
                Err(exc) => {
                    let reason = exc.kind().to_string();
                    state.events.push(Event::Failed(board.id.clone(), reason.clone()));
                    failed.insert(board.id.clone(), reason);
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

    /// 每块白板（包括删掉的）有了哪些改动。发给对方，对方据此给出这边缺的。
    pub fn have(&self) -> Result<Vec<u8>, String> {
        let ids: Vec<Box<str>> = self.every_board()?;
        let state = &mut *self.state();
        let mut writer = Writer::default();
        let mut haves = Vec::new();
        for id in ids {
            if let Some(slot) = self.load(state, &id) {
                haves.push((id, slot.board.have().clone()));
            }
        }
        writer.number(haves.len() as u64);
        for (id, have) in haves {
            writer.bytes(id.as_bytes());
            writer.have(&have);
        }
        Ok(writer.finish(1))
    }

    fn every_board(&self) -> Result<Vec<Box<str>>, String> {
        let mut ids: Vec<Box<str>> = self.state().open.keys().cloned().collect();
        for entry in fs::read_dir(self.root.join("boards")).map_err(|exc| exc.to_string())? {
            let path = entry.map_err(|exc| exc.to_string())?.path();
            if path.extension().is_some_and(|one| one == SUFFIX) {
                ids.extend(path.file_stem().and_then(|stem| stem.to_str()).filter(|id| is_board_id(id)).map(Box::from));
            }
        }
        ids.sort_unstable();
        ids.dedup();
        Ok(ids)
    }

    /// 对方缺的：每块一段。`theirs` 是对方的 [`Kernel::have`]。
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
        let haves = read().ok_or("内容不合法")?;
        let ids = self.every_board()?;
        let state = &mut *self.state();
        let mut out = Vec::new();
        for id in ids {
            let Some(slot) = self.load(state, &id) else { continue };
            let have = haves.get(&*id).cloned().unwrap_or_default();
            let changes = slot.board.changes(&have);
            if !changes.is_empty() {
                out.push(changes.pack());
            }
        }
        Ok(out)
    }

    /// 合进对方送来的一段。返回这一段让网页要做的操作；事件里也有。
    pub fn merge(&self, blob: &[u8]) -> Result<Merged, String> {
        let changes = Changes::unpack(blob)?;
        let id = changes.board.clone();
        if !is_board_id(&id) {
            return Err("白板的 id 不合法".into());
        }
        let state = &mut *self.state();
        if self.load(state, &id).is_none() {
            if state.locked.contains_key(&id) {
                return Err("这块白板在这台上读不全，先不合并".into());
            }
            self.insert(state, Board::new(&id, new_epoch(), Meta::blank()));
        }
        let (Some(slot), Some(clock)) = (state.open.get_mut(&id), state.clock.as_mut()) else {
            return Err("白板没有载入".into());
        };
        let merged = slot.board.merge(&changes, clock, new_epoch())?;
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
        let board = wbz::import(id, blob, new_epoch(), (self.now)())?;
        state.clock.as_mut().ok_or("没有时钟")?.observe(board.latest());
        self.insert(state, board);
        Ok(())
    }

    pub fn export_wbz(&self, id: &str) -> Option<Vec<u8>> {
        self.load(&mut self.state(), id).map(|slot| wbz::export(&slot.board))
    }
}
