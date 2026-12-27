//! 032「怎么对付数不清的边缘场景」：3 到 5 台设备随机打字、挪、删、撤销、断线、重启、断电、时钟乱走、
//! 消息乱序和重复。三条规则在每次送达之后和最后都查：
//!
//! 1. 收到的改动一样，内容就一样；
//! 2. 没有人删过的字和笔迹一定还在（删过的、删的人都见过的，一定不在）；
//! 3. 同步过的再送一次，什么都不变。
//!
//! 对不对由 [`Known`] 另外记账算出来：谁在什么时候知道哪些改动，用集合记，不看内核自己的时间和号。
//!
//! 平时跑一小批。大批：`WB_KERNEL_ROUNDS=300000 cargo test --release --test random`。
//! 失败时缩到最短的步骤打印出来，抄进文件末尾的 `kept` 就是一条固定的测试；`WB_KERNEL_SEED=<号>` 只跑那一轮。

mod common;

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fmt::Write;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::Mutex;

use common::made;
use serde_json::{json, Value};
use whiteboard_kernel::board::{Board, Receipt};
use whiteboard_kernel::clock::{Clock, Have};
use whiteboard_kernel::disk::{self, Place};
use whiteboard_kernel::kernel::snapshot_json;
use whiteboard_kernel::wire::Changes;

// ---------------------------------------------------------------- 步骤

/// 一步。数字在执行时按当时有的东西取余，所以删掉任何几步，剩下的照样能执行。
#[derive(Clone, Copy, Debug, PartialEq)]
enum Step {
    Draw(usize),
    NewBox(usize, usize),
    /// 哪台、哪个框、在哪里、删几个、打几个
    Type(usize, usize, usize, usize, usize),
    /// 同一个框里改两处，一次发出去
    Rewrite(usize, usize, usize, usize),
    Bold(usize, usize, usize),
    Move(usize, usize, usize),
    Colour(usize, usize, usize),
    Font(usize, usize, usize),
    Group(usize, usize, usize),
    Lock(usize, usize, usize),
    Rub(usize, usize, usize),
    Remove(usize, usize),
    Clear(usize),
    Undo(usize),
    Resend(usize, usize),
    Rename(usize, usize),
    DeleteBoard(usize),
    /// 照对方现在有的，把它缺的发出去（还在路上）
    Offer(usize, usize),
    /// 照自己以前某个时候有的算出一段发出去：对方可能接不上
    Push(usize, usize),
    /// 路上的某一条送到某台；最后一个数是单数时再留一份，以后重复送达
    Deliver(usize, usize, usize),
    Lose(usize),
    Save(usize),
    /// 正常重启：先存盘
    Restart(usize),
    /// 断电：回到上次存盘
    Crash(usize),
    /// 这台的钟跳到别处
    Skew(usize, usize),
    Wait(usize),
}
use Step::*;

struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        // splitmix64
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }
    fn below(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }
}

fn plan(seed: u64) -> (usize, Vec<Step>) {
    let mut rng = Rng(seed);
    let devices = 3 + rng.below(3);
    let count = 20 + rng.below(100);
    let steps = (0..count)
        .map(|_| {
            let d = rng.below(devices);
            let mut r = |n| rng.below(n);
            match r(100) {
                0..=7 => Draw(d),
                8..=10 => NewBox(d, r(4)),
                11..=28 => Type(d, r(64), r(64), r(4), r(4)),
                29..=31 => Rewrite(d, r(64), r(64), r(64)),
                32..=34 => Bold(d, r(64), r(64)),
                35..=41 => Move(d, r(64), r(1000)),
                42..=44 => Colour(d, r(64), r(1000)),
                45 => Font(d, r(64), r(1000)),
                46 if r(2) == 0 => Group(d, r(64), r(1000)),
                46 => Lock(d, r(64), r(1000)),
                47..=50 => Rub(d, r(64), r(1000)),
                51..=56 => Remove(d, r(64)),
                57 => Clear(d),
                58..=62 => Undo(d),
                63 => Resend(d, r(64)),
                64 => Rename(d, r(1000)),
                65 => DeleteBoard(d),
                66..=73 => Offer(d, r(devices)),
                74..=77 => Push(d, r(64)),
                78..=90 => Deliver(r(devices), r(64), r(4)),
                91 => Lose(r(64)),
                92..=93 => Save(d),
                94..=95 => Restart(d),
                96 => Crash(d),
                97..=98 => Skew(d, r(1000)),
                _ => Wait(r(1000)),
            }
        })
        .collect();
    (devices, steps)
}

// ---------------------------------------------------------------- 另外记的账

type Id = Rc<str>;

/// 一次改动。`knew`：做的时候知道这样东西上的哪些改动。
struct Change {
    knew: BTreeSet<usize>,
    /// 删掉（一样东西，或者整块板）
    removes: bool,
    /// 多出来的字。撤销会把删掉的字再打一遍，那是新的一份
    typed: BTreeMap<char, usize>,
    erased: BTreeSet<char>,
    /// 改成了什么：字段名和值
    fields: BTreeMap<&'static str, String>,
}

/// 一台设备知道哪些改动：每样东西一个集合。空的 id 是白板自己。
type Known = BTreeMap<Id, BTreeSet<usize>>;

const BOARD: &str = "";

#[derive(Default)]
struct Ledger {
    changes: Vec<Change>,
    /// 一起出现过的（形状、遮罩）和（排版、换行）。合并可以选一份，不能拼出谁都没见过的
    pairs: BTreeSet<String>,
    /// 同一个字有过两份、又删过其中一份的：分不清删的是哪一份，不数
    unclear: BTreeSet<char>,
}

impl Ledger {
    fn alive(&self, known: &BTreeSet<usize>) -> bool {
        known.iter().any(|&edit| {
            !self.changes[edit].removes
                && !known.iter().any(|&gone| self.changes[gone].removes && self.changes[gone].knew.contains(&edit))
        })
    }

    /// 白板还在不在：删它的人没见过的改动还在就在。
    fn board_alive(&self, known: &Known) -> bool {
        let own = &known[BOARD];
        let deletes: Vec<_> = own.iter().filter(|&&one| self.changes[one].removes).collect();
        known.values().flatten().any(|one| {
            !(own.contains(one) && self.changes[*one].removes)
                && deletes.iter().all(|&&gone| !self.changes[gone].knew.contains(one))
        })
    }

    /// 某个字段可以是哪些值：别的改动都没见过它、或者它自己是最后的。
    fn latest(&self, known: &BTreeSet<usize>, field: &str) -> Vec<(usize, &String)> {
        let writes: Vec<_> =
            known.iter().filter_map(|&one| Some((one, self.changes[one].fields.get(field)?))).collect();
        let last = |one: &usize| !writes.iter().any(|(other, _)| self.changes[*other].knew.contains(one));
        writes.iter().filter(|(one, _)| last(one)).copied().collect()
    }

    /// 应该有哪些字、各几份：打过的，减去删的人见过的。
    fn letters(&self, known: &BTreeSet<usize>) -> BTreeMap<char, usize> {
        let mut out = BTreeMap::new();
        for &typed in known {
            for (letter, count) in &self.changes[typed].typed {
                let erased = |&gone: &usize| {
                    self.changes[gone].erased.contains(letter) && self.changes[gone].knew.contains(&typed)
                };
                if !self.unclear.contains(letter) && !known.iter().any(erased) {
                    *out.entry(*letter).or_default() += count;
                }
            }
        }
        out
    }
}

/// 比较时看的字段。
fn fields(one: &Value) -> BTreeMap<&'static str, String> {
    let mut out = BTreeMap::new();
    let mut put = |key, value: Value| out.insert(key, value.to_string());
    ["color", "grp", "lock"].into_iter().for_each(|key| {
        put(key, one[key].clone());
    });
    if one["tool"] == "text" {
        let at = |i: usize| one["p"][i].as_f64().unwrap();
        put("corner", json!([at(0), at(1)]));
        put("size", json!([at(3) - at(0), at(4) - at(1)]));
        put("fs", one["fs"].clone());
    } else {
        put("shape", json!([one["p"], one["w"]]));
        put("m", one["m"].clone());
    }
    out
}

fn pair(one: &Value) -> String {
    if one["tool"] == "text" {
        let width = one["p"][3].as_f64().unwrap() - one["p"][0].as_f64().unwrap();
        json!([one["id"], one["x"], one["b"], one["fs"], width, one["br"]]).to_string()
    } else {
        json!([one["id"], one["p"], one["w"], one["m"]]).to_string()
    }
}

fn letters(one: &Value) -> BTreeMap<char, usize> {
    let mut out = BTreeMap::new();
    one["x"].as_str().unwrap_or_default().chars().for_each(|letter| *out.entry(letter).or_default() += 1);
    out
}

/// 占几个 UTF-16 位置。
fn units(words: &[char]) -> usize {
    words.iter().map(|one| one.len_utf16()).sum()
}

// ---------------------------------------------------------------- 设备

fn mark(stroke: &mut Value, key: &str, value: Value) {
    if value.is_null() {
        stroke.as_object_mut().unwrap().remove(key);
    } else {
        stroke[key] = value;
    }
}

/// 网页：只靠收到的操作维持自己的一份。
#[derive(Default)]
struct Page {
    strokes: BTreeMap<String, Value>,
    meta: Value,
}

impl Page {
    fn take(&mut self, snapshot: &Value) {
        let strokes = snapshot["strokes"].as_array().unwrap();
        self.strokes = strokes.iter().map(|one| (one["id"].as_str().unwrap().into(), one.clone())).collect();
        self.meta = snapshot["meta"].clone();
    }

    fn hear(&mut self, op: &str) {
        let op: Value = serde_json::from_str(op).unwrap();
        let list = |key: &str| op[key].as_array().cloned().unwrap_or_default();
        match op["op"].as_str().unwrap() {
            "add" => {
                for one in list("strokes") {
                    self.strokes.entry(one["id"].as_str().unwrap().into()).or_insert(one);
                }
            }
            "update" => {
                for one in list("strokes") {
                    self.strokes.entry(one["id"].as_str().unwrap().into()).and_modify(|old| {
                        // 和页面一样：update 不动分组和锁定
                        let marks = ["grp", "lock"].map(|key| (key, old[key].clone()));
                        *old = one;
                        marks.into_iter().for_each(|(key, value)| mark(old, key, value));
                    });
                }
            }
            "remove" => list("ids").iter().for_each(|id| {
                self.strokes.remove(id.as_str().unwrap());
            }),
            "mask" => {
                for one in list("masks") {
                    let stroke = self.strokes.get_mut(one["id"].as_str().unwrap()).unwrap();
                    if one["m"].as_array().unwrap().is_empty() {
                        stroke.as_object_mut().unwrap().remove("m");
                    } else {
                        stroke["m"] = one["m"].clone();
                    }
                }
            }
            "tag" => {
                for one in list("tags") {
                    let stroke = self.strokes.get_mut(one["id"].as_str().unwrap()).unwrap();
                    for key in ["grp", "lock"].into_iter().filter(|key| one.get(key).is_some()) {
                        mark(stroke, key, one[key].clone());
                    }
                }
            }
            "clear" => self.strokes.clear(),
            "meta" => self.meta = op["meta"].clone(),
            other => panic!("网页不认识 {other}"),
        }
    }
}

struct Phone {
    board: Board,
    clock: Clock,
    known: Known,
    skew: i64,
    disk: Disk,
    page: Page,
    undo: Vec<Vec<Value>>,
    sent: Vec<Value>,
    marks: Vec<Have>,
}

/// 盘上的文件。
struct Disk {
    blob: Vec<u8>,
    place: Option<Place>,
    known: Known,
}

struct Packet {
    blob: Vec<u8>,
    known: Known,
}

struct World {
    phones: Vec<Phone>,
    ledger: Ledger,
    road: Vec<Packet>,
    /// 所有发过的，最后全部再送一遍
    old: Vec<Rc<(Vec<u8>, Known)>>,
    time: i64,
    replicas: u64,
    ids: usize,
    letters: u32,
}

const TEXTS: &str = "text";

macro_rules! check {
    ($ok:expr, $($why:tt)+) => { if !$ok { return Err(format!($($why)+)); } };
}

fn any(board: &Board, id: &str) -> Option<Value> {
    board.any(id).map(|item| serde_json::to_value(board.wire(item)).unwrap())
}

fn snapshot(board: &Board) -> Value {
    serde_json::from_str(&snapshot_json(board)).unwrap()
}

impl World {
    fn new(devices: usize) -> World {
        let mut ledger = Ledger::default();
        // 建白板是第一次改动，大家都知道
        ledger.changes.push(Change {
            knew: BTreeSet::new(),
            removes: false,
            typed: BTreeMap::new(),
            erased: BTreeSet::new(),
            fields: BTreeMap::from([("name", "\"板\"".to_owned())]),
        });
        let known: Known = BTreeMap::from([(BOARD.into(), BTreeSet::from([0]))]);
        let mut world = World {
            phones: Vec::new(),
            ledger,
            road: Vec::new(),
            old: Vec::new(),
            time: 1_700_000_000_000,
            replicas: 100,
            ids: 0,
            letters: 0,
        };
        for _ in 0..devices {
            let board = Board::new("b", "e".into(), made());
            let (blob, place) = disk::whole(&board);
            let mut page = Page::default();
            page.take(&snapshot(&board));
            let mut clock = Clock::new(world.replica());
            clock.observe(board.latest());
            world.phones.push(Phone {
                disk: Disk { blob, place: Some(place), known: known.clone() },
                clock,
                board,
                known: known.clone(),
                skew: 0,
                page,
                undo: Vec::new(),
                sent: Vec::new(),
                marks: vec![Have::default()],
            });
        }
        world
    }

    fn replica(&mut self) -> u64 {
        self.replicas += 1;
        // 打散：yrs 按号的大小决定同一处的先后，不能总是编号小的在前
        Rng(self.replicas).next() >> 1
    }

    fn letter(&mut self) -> char {
        self.letters += 1;
        // 三个里有一个和表情一样占两个 UTF-16 位置
        char::from_u32(if self.letters.is_multiple_of(3) { 0x20000 } else { 0x4e00 } + self.letters).unwrap()
    }

    fn now(&mut self, d: usize) -> u64 {
        self.time += 7;
        (self.time + self.phones[d].skew).max(0) as u64
    }

    /// 本机做一件事：交给内核，再按屏幕上前后的差别记账。
    fn act(&mut self, d: usize, op: Value, undoable: bool) -> Result<(), String> {
        let now = self.now(d);
        let phone = &mut self.phones[d];
        let ids: Vec<Id> = match op["op"].as_str().unwrap() {
            "remove" => op["ids"].as_array().unwrap().iter().map(|id| id.as_str().unwrap().into()).collect(),
            "clear" => phone.board.shown().iter().map(|item| (*item.id).into()).collect(),
            "mask" => op["masks"].as_array().unwrap().iter().map(|one| one["id"].as_str().unwrap().into()).collect(),
            "tag" => op["tags"].as_array().unwrap().iter().map(|one| one["id"].as_str().unwrap().into()).collect(),
            "splice" => vec![op["id"].as_str().unwrap().into()],
            "meta" => vec![BOARD.into()],
            _ => op["strokes"].as_array().unwrap().iter().map(|one| one["id"].as_str().unwrap().into()).collect(),
        };
        let look = |board: &Board, id: &str| match id {
            BOARD => (Some(board.meta.json("b")), true),
            id => (any(board, id), board.get(id).is_some()),
        };
        let before: Vec<_> = ids.iter().map(|id| look(&phone.board, id)).collect();
        phone.marks.push(phone.board.have().clone());
        let receipt = phone.board.apply("", &op, &Value::Null, &mut phone.clock, now);
        let mut inverse = Vec::new();
        let mut any_change = false;
        for (id, (old, was)) in ids.iter().zip(before) {
            let (new, is) = look(&phone.board, id);
            if (&old, was) == (&new, is) {
                continue;
            }
            any_change = true;
            let known = phone.known.entry(id.clone()).or_default();
            let mut change = Change {
                knew: known.clone(),
                removes: was && !is,
                typed: BTreeMap::new(),
                erased: BTreeSet::new(),
                fields: BTreeMap::new(),
            };
            if &**id == BOARD {
                change.fields.insert("name", new.unwrap()["name"].to_string());
            } else {
                let new = new.unwrap();
                if !change.removes {
                    let had = old.as_ref().map(fields).unwrap_or_default();
                    let now = fields(&new);
                    let moved = had.get("shape") != now.get("shape");
                    // 挪动时遮罩跟着一起挪，算一起改了
                    let wrote = |key: &str, value: &String| had.get(key) != Some(value) || (key == "m" && moved);
                    change.fields = now.into_iter().filter(|(key, value)| wrote(key, value)).collect();
                    let (had, has) = (old.as_ref().map(letters).unwrap_or_default(), letters(&new));
                    let count = |all: &BTreeMap<char, usize>, letter| all.get(letter).copied().unwrap_or(0);
                    for letter in had.keys().chain(has.keys()) {
                        let (before, after) = (count(&had, letter), count(&has, letter));
                        if after > before {
                            change.typed.insert(*letter, after - before);
                        } else if after < before {
                            change.erased.insert(*letter);
                            if before > 1 {
                                self.ledger.unclear.insert(*letter);
                            }
                        }
                    }
                    self.ledger.pairs.insert(pair(&new));
                }
                match (was, is) {
                    (true, true) => {
                        let was = old.as_ref().unwrap();
                        let tag = json!({"id": &**id, "grp": was["grp"], "lock": was["lock"]});
                        inverse.push(json!({"op": "update", "strokes": [was]}));
                        inverse.push(json!({"op": "tag", "tags": [tag]}));
                    }
                    (true, false) => inverse.push(json!({"op": "restore", "strokes": [old]})),
                    _ => inverse.push(json!({"op": "remove", "ids": [&**id]})),
                }
            }
            known.insert(self.ledger.changes.len());
            self.ledger.changes.push(change);
        }
        match &receipt {
            Receipt::Applied { op, .. } => {
                check!(any_change, "说做了，屏幕上没有变化：{op}");
                phone.page.hear(op);
            }
            Receipt::Unchanged { .. } => check!(!any_change, "说没有变化，其实变了：{op}"),
            Receipt::Rejected { reason, .. } => return Err(format!("合法的操作被拒绝（{reason}）：{op}")),
        }
        if undoable && any_change {
            phone.undo.push(inverse);
            phone.sent.push(op);
        }
        self.inspect(d)
    }

    fn pick(&self, d: usize, which: usize, text: bool) -> Option<Value> {
        let all: Vec<Value> =
            self.phones[d].page.strokes.values().filter(|one| (one["tool"] == TEXTS) == text).cloned().collect();
        (!all.is_empty()).then(|| all[which % all.len()].clone())
    }

    fn step(&mut self, step: Step) -> Result<(), String> {
        let count = self.phones.len();
        let changed = |mut one: Value, key: &str, value: Value| {
            one[key] = value;
            json!({"op": "update", "strokes": [one]})
        };
        match step {
            Draw(d) => {
                self.ids += 1;
                let x = self.ids as f64;
                let mut one = json!({"id": format!("s{}", self.ids), "tool": "pen", "color": "#000000", "w": 3.0,
                    "dev": "", "p": [x, 0.0, 1.0, x + 5.0, 5.0, 0.0]});
                // 隔几笔来一样以后的版本才有的
                if self.ids.is_multiple_of(6) {
                    one["tool"] = "chart".into();
                    one["rows"] = json!([[1, null], "甲"]);
                }
                self.act(d, json!({"op": "add", "strokes": [one]}), true)
            }
            NewBox(d, n) => {
                self.ids += 1;
                let words: String = (0..n).map(|_| self.letter()).collect();
                let one = json!({"id": format!("t{}", self.ids), "tool": TEXTS, "color": "#000000", "w": 1.0, "dev": "",
                    "fs": 18.0, "x": words, "p": [0.0, 0.0, 0.0, 100.0, 20.0, 0.0]});
                self.act(d, json!({"op": "add", "strokes": [one]}), true)
            }
            Type(d, which, place, delete, insert) => {
                let Some(one) = self.pick(d, which, true) else { return Ok(()) };
                let mut words: Vec<char> = one["x"].as_str().unwrap().chars().collect();
                let at = place % (words.len() + 1);
                let end = (at + delete).min(words.len());
                let new: Vec<char> = (0..insert).map(|_| self.letter()).collect();
                if place % 2 == 0 {
                    let ins: String = new.iter().collect();
                    return self.act(
                        d,
                        json!({"op": "splice", "id": one["id"], "at": units(&words[..at]), "del": units(&words[at..end]), "ins": ins}),
                        true,
                    );
                }
                words.splice(at..end, new);
                let words: String = words.into_iter().collect();
                // 打字的那台顺手重新排版：框变高，换行位置重算
                let mut one = one;
                one["p"][4] = json!(20.0 + words.chars().count() as f64);
                one["br"] = if words.chars().count() > 2 { json!([1]) } else { Value::Null };
                self.act(d, changed(one, "x", json!(words)), true)
            }
            Rewrite(d, which, first, second) => {
                let Some(one) = self.pick(d, which, true) else { return Ok(()) };
                let mut words: Vec<char> = one["x"].as_str().unwrap().chars().collect();
                for place in [first, second] {
                    let (at, letter) = (place % (words.len() + 1), self.letter());
                    words.insert(at, letter);
                    words.remove(place / 7 % words.len());
                }
                self.act(d, changed(one, "x", json!(words.into_iter().collect::<String>())), true)
            }
            Bold(d, which, place) => {
                let Some(one) = self.pick(d, which, true) else { return Ok(()) };
                // 位置可能落在占两个位置的字中间
                let length = one["x"].as_str().unwrap().encode_utf16().count();
                if length == 0 {
                    return Ok(());
                }
                self.act(d, changed(one, "b", json!([place % length, length])), true)
            }
            Move(d, which, x) => {
                let Some(mut one) = self.pick(d, which, x % 3 == 0) else { return Ok(()) };
                for i in (0..one["p"].as_array().unwrap().len()).step_by(3) {
                    one["p"][i] = json!(one["p"][i].as_f64().unwrap() + x as f64 + 1.0);
                }
                self.act(d, json!({"op": "update", "strokes": [one]}), true)
            }
            Colour(d, which, n) => {
                let Some(one) = self.pick(d, which, n % 2 == 0) else { return Ok(()) };
                if one.get("rows").is_some() && n % 3 == 0 {
                    return self.act(d, changed(one, "rows", json!([n, [], false])), true);
                }
                self.act(d, changed(one, "color", json!(format!("#{n:06}"))), true)
            }
            Font(d, which, n) => {
                let Some(one) = self.pick(d, which, true) else { return Ok(()) };
                self.act(d, changed(one, "fs", json!(n as f64 + 1.0)), true)
            }
            Group(d, which, n) => {
                let Some(one) = self.pick(d, which, n % 2 == 0) else { return Ok(()) };
                let group = if n % 5 == 0 { Value::Null } else { json!(format!("g{}", n % 7)) };
                self.act(d, json!({"op": "tag", "tags": [{"id": one["id"], "grp": group}]}), true)
            }
            Lock(d, which, n) => {
                let Some(one) = self.pick(d, which, n % 2 == 0) else { return Ok(()) };
                let lock = if n % 3 == 0 { Value::Null } else { json!(1) };
                self.act(d, json!({"op": "tag", "tags": [{"id": one["id"], "lock": lock}]}), true)
            }
            Rub(d, which, n) => {
                let Some(one) = self.pick(d, which, false) else { return Ok(()) };
                let mask = if n % 5 == 0 { json!([]) } else { json!([[n as f64 + 1.0, 0.0, 0.0, 1.0, 1.0]]) };
                self.act(d, json!({"op": "mask", "masks": [{"id": one["id"], "m": mask}]}), true)
            }
            Remove(d, which) => {
                let Some(one) = self.pick(d, which, which % 2 == 0) else { return Ok(()) };
                self.act(d, json!({"op": "remove", "ids": [one["id"]]}), true)
            }
            Clear(d) => self.act(d, json!({"op": "clear"}), true),
            Undo(d) => {
                for op in self.phones[d].undo.pop().unwrap_or_default() {
                    self.act(d, op, false)?;
                }
                Ok(())
            }
            // 回执丢了：页面把以前的新建又发一遍（换了号，靠 cid 也认不出来）
            Resend(d, which) => {
                let adds: Vec<Value> = self.phones[d].sent.iter().filter(|op| op["op"] == "add").cloned().collect();
                if adds.is_empty() {
                    return Ok(());
                }
                let op = adds[which % adds.len()].clone();
                let id = op["strokes"][0]["id"].as_str().unwrap();
                if self.phones[d].board.any(id).is_none() {
                    return Ok(()); // 断电丢掉的那一笔：重发就是新建，不在这里查
                }
                let before = snapshot(&self.phones[d].board);
                self.act(d, op, false)?;
                check!(snapshot(&self.phones[d].board) == before, "重发一次新建，内容变了");
                Ok(())
            }
            Rename(d, n) => self.act(d, json!({"op": "meta", "meta": {"name": format!("板{n}")}}), false),
            DeleteBoard(d) => {
                let now = self.now(d);
                let phone = &mut self.phones[d];
                if !phone.board.alive() {
                    return Ok(());
                }
                let knew = phone.known.values().flatten().copied().collect();
                phone.board.delete(&mut phone.clock, now);
                phone.known.get_mut(BOARD).unwrap().insert(self.ledger.changes.len());
                self.ledger.changes.push(Change {
                    knew,
                    removes: true,
                    typed: BTreeMap::new(),
                    erased: BTreeSet::new(),
                    fields: BTreeMap::new(),
                });
                self.inspect(d)
            }
            Offer(from, to) => {
                let have = self.phones[to].board.have().clone();
                self.send(from, &have);
                Ok(())
            }
            Push(from, which) => {
                let marks = &self.phones[from].marks;
                let have = marks[marks.len() - 1 - which % marks.len().min(6)].clone();
                self.send(from, &have);
                Ok(())
            }
            Deliver(to, which, keep) => {
                if self.road.is_empty() {
                    return Ok(());
                }
                let which = which % self.road.len();
                let packet = if keep % 2 == 1 {
                    Packet { blob: self.road[which].blob.clone(), known: self.road[which].known.clone() }
                } else {
                    self.road.swap_remove(which)
                };
                self.receive(to, &packet.blob, &packet.known).map(|_| ())
            }
            Lose(which) => {
                if !self.road.is_empty() {
                    let which = which % self.road.len();
                    self.road.swap_remove(which);
                }
                Ok(())
            }
            Save(d) => {
                self.save(d);
                Ok(())
            }
            Restart(d) => {
                self.save(d);
                let before = disk::whole(&self.phones[d].board).0;
                self.boot(d)?;
                check!(disk::whole(&self.phones[d].board).0 == before, "重启之后和之前不一样");
                Ok(())
            }
            Crash(d) => {
                // 正写到一半：接在后面的那段只有前面一截
                let phone = &mut self.phones[d];
                let part = disk::part(&phone.board.take_unsaved());
                // 末尾已经有没写完的一段时不会再往后接，整块重写是换文件，断电留下的还是旧的
                if phone.disk.place.is_some() {
                    phone.disk.blob.extend(&part[..self.time as usize % part.len()]);
                }
                self.boot(d)
            }
            Skew(d, n) => {
                // 差几毫秒到前后三十年
                let sizes = [5, 1000, 3_600_000, 86_400_000 * 3, 86_400_000 * 365 * 30];
                self.phones[d].skew = sizes[n % 5] * (n as i64 % 7 - 3);
                Ok(())
            }
            Wait(n) => {
                self.time += n as i64 * 1000;
                check!(count > 0, "没有设备");
                Ok(())
            }
        }
    }

    fn save(&mut self, d: usize) {
        let phone = &mut self.phones[d];
        let segment = phone.board.take_unsaved();
        if let Some(place) = &mut phone.disk.place {
            let part = disk::part(&segment);
            place.length += part.len() as u64;
            phone.disk.blob.extend(part);
        } else {
            let (blob, place) = disk::whole(&phone.board);
            (phone.disk.blob, phone.disk.place) = (blob, Some(place));
        }
        phone.disk.known = phone.known.clone();
    }

    fn boot(&mut self, d: usize) -> Result<(), String> {
        let replica = self.replica();
        let phone = &mut self.phones[d];
        let read = disk::read(&phone.disk.blob, "e".into());
        let listing = disk::listing(&mut std::io::Cursor::new(&phone.disk.blob));
        (phone.board, phone.disk.place) = read.map_err(|why| format!("存的盘读不回来：{why}"))?;
        let listing = listing.map_err(|why| format!("存的盘列不出来：{why}"))?;
        check!(&listing.have == phone.board.have(), "文件头里说有的和读出来的不一样");
        check!(listing.meta == phone.board.shown_meta(), "文件头里的元数据和读出来的不一样");
        phone.known = phone.disk.known.clone();
        phone.clock = Clock::new(replica);
        phone.clock.observe(phone.board.latest());
        phone.page.take(&snapshot(&phone.board));
        phone.undo.clear();
        phone.marks = vec![phone.board.have().clone()];
        self.inspect(d)
    }

    fn send(&mut self, from: usize, have: &Have) -> Rc<(Vec<u8>, Known)> {
        let phone = &self.phones[from];
        let changes = phone.board.changes(have);
        // 路上这一段带着哪些改动：里面每样东西都是整份，所以是发送的人对它知道的全部
        let mut known: Known = changes
            .items
            .iter()
            .map(|item| {
                let id: Id = (*item.id).into();
                (id.clone(), phone.known[&id].clone())
            })
            .collect();
        if changes.meta.is_some() {
            known.insert(BOARD.into(), phone.known[BOARD].clone());
        }
        let packet = Rc::new((changes.pack(), known));
        self.road.push(Packet { blob: packet.0.clone(), known: packet.1.clone() });
        self.old.push(packet.clone());
        packet
    }

    /// 送到。返回内容变了没有。
    fn receive(&mut self, to: usize, blob: &[u8], known: &Known) -> Result<bool, String> {
        let phone = &mut self.phones[to];
        let fresh = known.iter().any(|(id, some)| phone.known.get(id).is_none_or(|mine| !some.is_subset(mine)));
        let before = snapshot(&phone.board);
        let changes = Changes::unpack(blob)?;
        phone.marks.push(phone.board.have().clone());
        let merged = phone.board.merge(&changes, &mut phone.clock, "x".into())?;
        for (id, some) in known {
            phone.known.entry(id.clone()).or_default().extend(some);
        }
        if !fresh {
            check!(merged.ops.is_empty(), "没有新的改动，却让网页动了：{:?}", merged.ops);
            check!(snapshot(&phone.board)["strokes"] == before["strokes"], "没有新的改动，内容却变了");
        }
        merged.ops.iter().for_each(|op| phone.page.hear(op));
        check!(!merged.reset, "没有人整块换过，序号不该变");
        self.inspect(to)?;
        Ok(merged.changed)
    }

    /// 屏幕上的和账上的对一遍。
    fn inspect(&self, d: usize) -> Result<(), String> {
        let phone = &self.phones[d];
        let ledger = &self.ledger;
        let shown = snapshot(&phone.board);
        check!(phone.board.alive() == ledger.board_alive(&phone.known), "第 {d} 台：白板该不该在，弄错了");
        let names = ledger.latest(&phone.known[BOARD], "name");
        let name = shown["meta"]["name"].to_string();
        check!(names.iter().any(|(_, one)| *one == &name), "第 {d} 台：名字不是最后改的");
        let strokes: HashMap<&str, &Value> =
            shown["strokes"].as_array().unwrap().iter().map(|one| (one["id"].as_str().unwrap(), one)).collect();
        for (id, known) in phone.known.iter().filter(|(id, _)| &***id != BOARD) {
            let Some(one) = strokes.get(&**id) else {
                check!(!ledger.alive(known), "第 {d} 台：{id} 没人删（或者删的人没见过后来的改动），却不见了");
                continue;
            };
            check!(ledger.alive(known), "第 {d} 台：{id} 删了又回来了");
            let now = fields(one);
            for (field, value) in &now {
                let last = ledger.latest(known, field);
                let mine = last.iter().any(|(_, one)| one == &value);
                if *field != "m" {
                    check!(mine, "第 {d} 台：{id} 的 {field} 是 {value}，应该是 {last:?} 里的一个");
                } else {
                    // 形状被另一台改过的话遮罩可以不要，但不能套在别的形状上
                    check!(value == "null" || mine, "第 {d} 台：{id} 的遮罩是 {value}，应该是 {last:?}");
                    let shapes = ledger.latest(known, "shape");
                    if let ([(rubbed, want)], [(moved, _)]) = (&last[..], &shapes[..]) {
                        let after = rubbed == moved || ledger.changes[*rubbed].knew.contains(moved);
                        check!(!after || want == &value, "第 {d} 台：{id} 蹭掉的地方丢了：{value}，应该是 {want}");
                    }
                }
            }
            if one["m"] != Value::Null || one["br"] != Value::Null {
                check!(ledger.pairs.contains(&pair(one)), "第 {d} 台：{id} 拼出了谁都没见过的样子 {one}");
            }
            if one["tool"] == TEXTS {
                let (mut has, want) = (letters(one), ledger.letters(known));
                has.retain(|letter, _| !ledger.unclear.contains(letter));
                check!(has == want, "第 {d} 台：{id} 的字是 {}，应该正好有 {want:?}", one["x"]);
            }
        }
        check!(strokes.len() <= phone.known.len(), "第 {d} 台：多出了东西");
        // 网页一直听着操作，看到的要和内核里的一样
        let heard: Vec<&Value> = phone.page.strokes.values().collect();
        let mut kept: Vec<&Value> = strokes.values().copied().collect();
        kept.sort_by_key(|one| one["id"].as_str());
        check!(heard == kept, "第 {d} 台：网页上的和内核里的不一样\n{heard:?}\n{kept:?}");
        check!(phone.page.meta["name"] == shown["meta"]["name"], "第 {d} 台：网页上的名字不对");
        // 知道的一样，内容就一样
        for (other, phone) in self.phones.iter().enumerate().filter(|(_, one)| one.known == phone.known) {
            check!(snapshot(&phone.board)["strokes"] == shown["strokes"], "第 {d}、{other} 台知道的一样，内容不一样");
        }
        Ok(())
    }

    /// 每两台互相补齐，然后全都要一样，谁也没有要给谁的。
    fn meet(&mut self) -> Result<(Value, bool), String> {
        let count = self.phones.len();
        for round in 0..3 {
            for from in 0..count {
                for to in (0..count).filter(|to| *to != from) {
                    let have = self.phones[to].board.have().clone();
                    if round == 2 {
                        let more = self.phones[from].board.changes(&have);
                        check!(more.is_empty(), "都同步过了，第 {from} 台还有要发给第 {to} 台的：{more:?}");
                        continue;
                    }
                    let packet = self.send(from, &have);
                    self.road.clear();
                    self.receive(to, &packet.0, &packet.1)?;
                }
            }
        }
        let first = (snapshot(&self.phones[0].board)["strokes"].clone(), self.phones[0].board.alive());
        for phone in &self.phones {
            check!(
                phone.known == self.phones[0].known,
                "有的设备没收全：{:?} 和 {:?}",
                phone.known,
                self.phones[0].known
            );
            check!((snapshot(&phone.board)["strokes"].clone(), phone.board.alive()) == first, "同步完两台不一样");
        }
        Ok(first)
    }

    /// 连上，再查重复送达和换个先后。
    fn finish(&mut self, seed: u64) -> Result<(), String> {
        let count = self.phones.len();
        while let Some(packet) = self.road.pop() {
            self.receive(self.road.len() % count, &packet.blob, &packet.known)?;
        }
        self.meet()?;
        // 收到之后还没存就断电的，这时才又送到
        for (i, packet) in self.old.clone().iter().enumerate() {
            self.receive(i % count, &packet.0, &packet.1)?;
        }
        let first = self.meet()?;
        // 发过的全部打乱再送一遍，中间存盘重开一次：什么都不变
        self.save(0);
        self.boot(0)?;
        let mut old = self.old.clone();
        let mut rng = Rng(seed ^ 0xfeed);
        for i in (1..old.len()).rev() {
            old.swap(i, rng.below(i + 1));
        }
        for packet in &old {
            check!(!self.receive(0, &packet.0, &packet.1)?, "同步过的再送一次，变了");
        }
        // 一台新设备，按打乱的先后收到全部，最后也一样
        let mut late = Board::new("b", "e".into(), made());
        let mut clock = Clock::new(1);
        let whole = Rc::new((self.phones[1].board.changes(&Have::default()).pack(), Known::new()));
        let place = rng.below(old.len() + 1);
        old.insert(place, whole);
        for packet in &old {
            late.merge(&Changes::unpack(&packet.0)?, &mut clock, "x".into())?;
        }
        check!((snapshot(&late)["strokes"].clone(), late.alive()) == first, "按别的先后收到，结果不一样");
        Ok(())
    }
}

// ---------------------------------------------------------------- 跑、缩短

fn run(devices: usize, steps: &[Step], seed: u64) -> Result<(), String> {
    let attempt = || {
        let mut world = World::new(devices);
        for (i, step) in steps.iter().enumerate() {
            world.step(*step).map_err(|why| format!("第 {i} 步 {step:?} 之后：{why}"))?;
        }
        world.finish(seed).map_err(|why| format!("最后：{why}"))
    };
    catch_unwind(AssertUnwindSafe(attempt)).unwrap_or_else(|panic| {
        let why = panic.downcast_ref::<String>().cloned().or(panic.downcast_ref::<&str>().map(|one| (*one).into()));
        Err(format!("崩了：{}", why.unwrap_or_default()))
    })
}

/// 去掉步骤、少几台设备，只要还失败就接着去，直到一步都去不掉。
fn shrink(mut devices: usize, mut steps: Vec<Step>, seed: u64) -> (usize, Vec<Step>, String) {
    let mut why = run(devices, &steps, seed).expect_err("本来就没有失败");
    let mut size = steps.len().max(1);
    loop {
        let mut smaller = false;
        let mut at = 0;
        while at < steps.len() {
            let mut fewer = steps.clone();
            fewer.drain(at..(at + size).min(steps.len()));
            match run(devices, &fewer, seed) {
                Err(reason) => (steps, why, smaller) = (fewer, reason, true),
                Ok(()) => at += size,
            }
        }
        let last = devices - 1;
        let fits = |step: &Step| match *step {
            Offer(from, to) => from != last && to != last,
            Lose(_) | Wait(_) => true,
            _ => {
                !format!("{step:?}").contains(&format!("({last},"))
                    && !format!("{step:?}").contains(&format!("({last})"))
            }
        };
        if devices > 2 && steps.iter().all(fits) {
            if let Err(reason) = run(devices - 1, &steps, seed) {
                (devices, why, smaller) = (devices - 1, reason, true);
            }
        }
        if size == 1 && !smaller {
            return (devices, steps, why);
        }
        size = (size / 2).max(1);
    }
}

fn report(seed: u64) -> String {
    let (devices, steps) = plan(seed);
    let before = steps.len();
    let (devices, steps, why) = shrink(devices, steps, seed);
    let mut out = format!("第 {seed} 轮失败，{before} 步缩到 {}：{why}\n    run({devices}, &[", steps.len());
    steps.iter().for_each(|step| write!(out, "{step:?}, ").unwrap());
    out + &format!("], {seed}).unwrap();")
}

fn number(name: &str) -> Option<u64> {
    std::env::var(name).ok().map(|value| value.parse().unwrap_or_else(|_| panic!("{name} 要是一个数")))
}

#[test]
fn the_three_rules_hold_whatever_happens() {
    if let Some(seed) = number("WB_KERNEL_SEED") {
        let (devices, steps) = plan(seed);
        assert!(run(devices, &steps, seed).is_ok(), "{}", report(seed));
        return;
    }
    let rounds = number("WB_KERNEL_ROUNDS").unwrap_or(1000);
    let first = number("WB_KERNEL_FIRST").unwrap_or(0);
    let threads = number("WB_KERNEL_THREADS").unwrap_or(2);
    let (next, failed, steps_done) = (AtomicU64::new(first), Mutex::new(None), AtomicUsize::new(0));
    std::thread::scope(|scope| {
        for _ in 0..threads {
            scope.spawn(|| loop {
                let seed = next.fetch_add(1, Ordering::Relaxed);
                if seed >= first + rounds || failed.lock().unwrap().is_some() {
                    return;
                }
                let (devices, steps) = plan(seed);
                steps_done.fetch_add(steps.len(), Ordering::Relaxed);
                if run(devices, &steps, seed).is_err() {
                    failed.lock().unwrap().get_or_insert(seed);
                }
            });
        }
    });
    println!("{rounds} 轮，共 {} 步", steps_done.load(Ordering::Relaxed));
    let failed: Option<u64> = failed.into_inner().unwrap();
    assert!(failed.is_none(), "{}", report(failed.unwrap()));
}

/// 以前失败过、缩到最短的步骤。
#[test]
fn kept() {
    #[rustfmt::skip]
    let kept: &[(usize, &[Step])] = &[
        // 一台给一个字加粗，另一台删掉它、又在旁边打字：几段到的先后不同，一台显示粗体、一台不显示
        (4, &[Offer(3, 1), Offer(3, 1), Deliver(0, 49, 2), NewBox(3, 0), Offer(3, 1), Type(3, 29, 23, 0, 1), Offer(2, 1), Deliver(0, 43, 0),
              Offer(0, 2), Push(2, 39), Offer(1, 3), Offer(1, 0), Offer(3, 0), Deliver(1, 62, 3), Type(0, 4, 44, 1, 3),
              Type(3, 63, 40, 1, 2), Bold(1, 39, 41), Offer(1, 0), Push(3, 27)]),
        // 光标处什么都没删没打，也当成一次改动
        (2, &[NewBox(0, 0), Type(0, 49, 8, 3, 0)]),
        // 比较前后两份文字时，把没动过的字也删了重打：另一台删掉的那个字又回来了
        (5, &[NewBox(4, 0), Type(4, 20, 43, 0, 3), Type(4, 7, 63, 0, 3), Push(4, 24), Deliver(2, 39, 3),
              Type(2, 56, 55, 3, 2), Type(2, 58, 12, 3, 2), Deliver(1, 18, 1), Rewrite(1, 31, 12, 17)]),
        // 中间缺了几段时删整块白板：缺的那段里有别人写的，却当成见过了
        (2, &[Draw(0), Rub(0, 58, 452), Draw(0), Push(0, 20), Deliver(1, 13, 2), DeleteBoard(1)]),
        // 反过来：屏幕上看得见的都见过了，删了却删不掉
        (4, &[NewBox(3, 2), Restart(3), Move(3, 24, 54), Push(3, 15), Deliver(1, 23, 3), DeleteBoard(1)]),
        // 清空动了几样东西，只到了一样就记成全到了，剩下的再也没人送
        (5, &[Draw(3), Push(3, 11), Deliver(4, 10, 2), NewBox(3, 2), Clear(3), NewBox(4, 1), Draw(3), Move(4, 51, 184),
              Offer(4, 1), Remove(3, 61), Deliver(3, 23, 0), Move(3, 32, 435), Type(3, 30, 33, 0, 0), Push(3, 22)]),
        // 发的那台断电丢了改动，别人手里的那一份每次同步都要再送一遍
        (3, &[NewBox(0, 2), Offer(2, 0), Offer(0, 2), Offer(0, 2), Deliver(1, 47, 1), Deliver(1, 24, 2), Deliver(2, 1, 2),
              Crash(0), Type(2, 58, 3, 0, 2), Offer(2, 1), Deliver(1, 0, 0), Crash(1), Crash(2)]),
        // 粗体的位置落在占两个位置的字中间：两边合并之后这个字变成两个「�」
        (3, &[NewBox(1, 3), Type(1, 52, 43, 0, 1), Type(1, 48, 29, 1, 2), Offer(1, 2), Type(1, 18, 9, 3, 2), Deliver(0, 19, 0),
              Bold(0, 24, 11)]),
    ];
    for (devices, steps) in kept {
        run(*devices, steps, 0).unwrap();
    }
}
