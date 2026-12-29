//! iPad 自己的白板库：没有 Mac 时，网页的每条消息由它回答。
//!
//! 说的是和 Mac 一样的话（docs/protocol.md），网页分不出来。只进出文字和字节：连接由外面的人接
//! （iPad 外壳、测试里的一个小服务），这里不碰网络。要发出去的攒在里面，用 [`Host::next`] 取。
//!
//! 对着 Mac 上的 whiteboard/hub.py 和 inksync 的 server.py、hub.py。没有做的：速写、嵌入的应用。
//! 导出只做白板文件，别的格式由网页算、外壳画，原件由 `pdf` 拼。

mod files;
pub(crate) use files::is_picture;

use std::collections::{BTreeMap, BTreeSet, HashMap, VecDeque};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard};

use serde::Serialize;
use serde_json::value::{to_raw_value, RawValue};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

use crate::board::Receipt;
use crate::disk;
use crate::kernel::{is_board_id, new_id, Event, Kernel, Now};
use crate::peer::{Ask, Own, Peer, Round, Twice};
use crate::shelf::{folder_name, folder_of, id_of, trashed_at, Shelf};
use crate::wire::Changes;

const PROTOCOL: u64 = 2;
const NOTE_WIDTH: f64 = 1000.0;
const NAME: usize = 64;
const COPY: &str = " 副本";
const DEVICE_NAME: usize = 40;
const VIEW_LIMIT: f64 = 1e7;
/// 网页每 3 秒再报一次（devices.js 的 EDIT_REPORT_MS），这么久没再报就放开，毫秒
const EDITING_TTL: u64 = 10_000;
const THUMB_BYTES: usize = 512 * 1024;
/// 回收站里放这么久就清掉，秒
const TRASH_TTL: f64 = 30.0 * 86400.0;
/// 隔这么久清一次，秒
const SWEEP_EVERY: f64 = 3600.0;
/// 只有白板应用自己能改的
const PROTECTED: [&str; 4] = ["folder", "doc", "app", "trashed"];
/// 一张空白的图：还没有缩略图的白板用
const BLANK: &[u8] = &[
    137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 3, 0, 0, 0, 2, 8, 6, 0, 0, 0, 157, 116, 102,
    26, 0, 0, 0, 14, 73, 68, 65, 84, 120, 218, 99, 248, 143, 4, 24, 144, 57, 0, 54, 241, 23, 233, 61, 127, 139, 180, 0,
    0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130,
];

/// 一条要发出去的：给哪条连接，说什么；None 是断开它。
pub type Outgoing = (u64, Option<String>);

type Message = BTreeMap<&'static str, Box<RawValue>>;

/// 对一个 HTTP 请求的回答。
pub struct Reply {
    pub status: u16,
    pub kind: &'static str,
    pub body: Vec<u8>,
}

#[derive(Default)]
struct Conn {
    client: String,
    joined: bool,
    /// 跟着现在这一块：白板应用的页面都是
    follow: bool,
    readonly: bool,
    device: String,
    board: String,
    name: String,
    view: Value,
    /// 正在编辑的文字框，别的设备上暂时不能改
    editing: Value,
    /// 到这个时候还没再报就放开它，毫秒：设备睡着了时连接不会马上断开
    editing_until: u64,
    /// 上次告诉它的设备名单
    told: Value,
    /// 连上时说过由它来发的操作
    pending: BTreeSet<String>,
}

struct Room {
    shelf: Shelf,
    conns: BTreeMap<u64, Conn>,
    last: u64,
    out: VecDeque<Outgoing>,
    /// 存不下的原因，"" 是都存下了
    unsaved: &'static str,
    swept: f64,
    /// 等着选页的
    staged: Vec<files::Staged>,
}

pub struct Host {
    kernel: Kernel,
    root: PathBuf,
    now: Now,
    /// 握手时告诉网页的：`{"server": {...}, "info": {...}}`
    about: Value,
    run: String,
    room: Mutex<Room>,
}

fn raw(value: &(impl Serialize + ?Sized)) -> Box<RawValue> {
    to_raw_value(value).expect("都是能写成 JSON 的值")
}

fn raw_op(op: &Arc<str>) -> Box<RawValue> {
    RawValue::from_string(op.to_string()).expect("内核给的操作是 JSON")
}

fn reply(status: u16, value: Value) -> Reply {
    Reply { status, kind: "application/json", body: value.to_string().into() }
}

fn text<'a>(msg: &'a Value, key: &str) -> &'a str {
    msg[key].as_str().unwrap_or_default()
}

fn short(raw: &str, limit: usize) -> String {
    raw.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(limit).collect()
}

/// 内核的 epoch 后面接上白板的标记和版面，网页按「.」分开看（net.js 的 sameBoard、moves.js 的 layoutIn）。
fn full_epoch(heading: &Value) -> String {
    let meta = &heading["meta"];
    // 和 Mac 的 hub.py 的 _tag 一样算：页面从一边换到另一边时，要认得出还是同一块，没收到回执的几步才会接着发
    let mark = Sha256::digest(format!("{}:{}", text(meta, "id"), meta["created"]));
    let epoch = format!("{}.0.{:02x}{:02x}{:02x}{:02x}", text(heading, "epoch"), mark[0], mark[1], mark[2], mark[3]);
    match text(heading, "layout") {
        "" => epoch,
        layout => format!("{epoch}.{layout}"),
    }
}

/// 网页带回来的 epoch 里内核的那一段和版面。
fn parts(epoch: &str) -> (&str, Option<&str>) {
    let mut parts = epoch.split('.');
    (parts.next().unwrap_or_default(), parts.nth(2))
}

/// 两份内容一样不一样。没有、null、false、空的当成一样；坐标存的时候会取整，差一点点不算。
fn alike(a: &Value, b: &Value) -> bool {
    let empty = |one: &Value| match one {
        Value::Null | Value::Bool(false) => true,
        Value::Array(list) => list.is_empty(),
        Value::Number(one) => one.as_f64() == Some(0.0),
        _ => false,
    };
    match (a, b) {
        (Value::Number(a), Value::Number(b)) => {
            (a.as_f64().unwrap_or_default() - b.as_f64().unwrap_or_default()).abs() < 0.07
        }
        (Value::Array(a), Value::Array(b)) => a.len() == b.len() && a.iter().zip(b).all(|(a, b)| alike(a, b)),
        _ => a == b || (empty(a) && empty(b)),
    }
}

fn same_box(sent: &Value, now: &Value) -> bool {
    ["x", "b", "color", "aw", "fs", "lh", "p"].iter().all(|key| alike(&sent[*key], &now[*key]))
}

/// 界面上显示的名字，同 models.py 的 display_name。
fn display_name(meta: &Value) -> String {
    let doc = &meta["data"]["doc"];
    match (text(meta, "name"), text(doc, "name")) {
        ("", "") if doc.is_object() => "文档".into(),
        ("", "") if text(&meta["canvas"], "mode") == "column" => "笔记".into(),
        ("", "") => "白板".into(),
        ("", file) => file.rsplit_once('.').map_or(file, |(stem, _)| if stem.is_empty() { file } else { stem }).into(),
        (name, _) => name.into(),
    }
}

fn is_thing_id(id: &str) -> bool {
    (1..=64).contains(&id.len()) && id.bytes().all(|c| c.is_ascii_alphanumeric() || b"_.:-".contains(&c))
}

fn parse_view(raw: &Value) -> Option<Value> {
    let board = raw["board"].as_str().filter(|board| !board.is_empty())?;
    let edge = |key: &str| raw[key].as_f64().filter(|v| v.abs() <= VIEW_LIMIT).map(|v| (v * 100.0).round() / 100.0);
    let (x0, y0, x1, y1) = (edge("x0")?, edge("y0")?, edge("x1")?, edge("y1")?);
    (x1 > x0 && y1 > y0)
        .then(|| json!({"board": board.chars().take(64).collect::<String>(), "x0": x0, "y0": y0, "x1": x1, "y1": y1}))
}

impl Host {
    /// `about`：`{"server": {"name", "version", "build"}, "info": {…}}`，握手时原样告诉网页。
    pub fn open(root: &Path, about: Value) -> Result<Host, String> {
        Self::with(Kernel::open(root)?, root, crate::kernel::clock(), about)
    }

    pub fn with(kernel: Kernel, root: &Path, now: Now, about: Value) -> Result<Host, String> {
        fs::create_dir_all(root.join("thumbs")).map_err(|exc| format!("打不开白板库：{exc}"))?;
        let room = Room {
            shelf: Shelf::read(root),
            conns: BTreeMap::new(),
            last: 0,
            out: VecDeque::new(),
            unsaved: "",
            swept: f64::MIN,
            staged: Vec::new(),
        };
        let host = Host { kernel, root: root.into(), now, about, run: new_id(), room: Mutex::new(room) };
        host.make_folders().map_err(|exc| format!("打不开白板库：{exc}"))?;
        host.work(|room| {
            for meta in host.metas(room).iter().filter(|meta| trashed_at(meta).is_none()) {
                room.shelf.add_folder(&folder_of(meta));
            }
            host.sweep(room);
            host.ensure_current(room);
        });
        Ok(host)
    }

    pub fn kernel(&self) -> &Kernel {
        &self.kernel
    }

    fn room(&self) -> MutexGuard<'_, Room> {
        self.room.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// 做一件事，之后把内核里发生的告诉大家，存下排列和文件夹。
    fn work<T>(&self, job: impl FnOnce(&mut Room) -> T) -> T {
        let room = &mut *self.room();
        let done = job(room);
        self.spread(room, None);
        if let Err(exc) = room.shelf.save() {
            eprintln!("Host::work：library.json 存不下，下次再存：{exc}");
        }
        done
    }

    // ------------------------------------------------------------ 连接

    pub fn connect(&self) -> u64 {
        let room = &mut *self.room();
        room.last += 1;
        room.conns.insert(room.last, Conn::default());
        room.last
    }

    pub fn gone(&self, conn: u64) {
        self.work(|room| {
            if room.conns.remove(&conn).is_some_and(|conn| conn.follow) {
                self.tell_devices(room);
            }
        });
    }

    /// 下一条要发的，按先后。
    pub fn next(&self) -> Option<Outgoing> {
        self.room().out.pop_front()
    }

    /// 网页发来一条。看不懂的不理。
    pub fn receive(&self, conn: u64, words: &str) {
        let Ok(msg) = serde_json::from_str::<Value>(words) else {
            eprintln!("Host::receive：收到的不是 JSON，不理");
            return;
        };
        self.work(|room| {
            let Some(joined) = room.conns.get(&conn).map(|conn| conn.joined) else { return };
            match text(&msg, "t") {
                "hello" if !joined => self.hello(room, conn, &msg),
                _ if !joined => {}
                "ping" => self.say(room, conn, &json!({"t": "pong", "ts": msg["ts"]})),
                "open" => self.go(room, conn, &msg),
                "op" => self.op(room, conn, &msg),
                "live" => self.live(room, conn, msg),
                "view" => self.view(room, conn, &msg),
                kind => self.arrange(room, conn, kind, &msg),
            }
        });
    }

    fn say(&self, room: &mut Room, conn: u64, msg: &(impl Serialize + ?Sized)) {
        room.out.push_back((conn, Some(serde_json::to_string(msg).expect("都是能写成 JSON 的值"))));
    }

    fn refuse(&self, room: &mut Room, conn: u64, reason: &str) {
        self.say(room, conn, &json!({"t": "error", "reason": reason, "supported": [PROTOCOL]}));
        room.out.push_back((conn, None));
    }

    fn hello(&self, room: &mut Room, conn: u64, msg: &Value) {
        if !msg["v"].is_null() && msg["v"].as_u64() != Some(PROTOCOL) {
            return self.refuse(room, conn, "version");
        }
        if !text(msg, "space").is_empty() {
            return self.refuse(room, conn, "space");
        }
        let follow = msg["follow"] == true || msg["board"].is_null();
        let board = if follow {
            self.lead(room, msg);
            self.ensure_current(room);
            room.shelf.current.clone()
        } else {
            text(msg, "board").into()
        };
        if let Err(reason) = self.admit(&board, &msg["create"]) {
            return self.refuse(room, conn, reason);
        }
        let given = text(msg, "client");
        let good = (4..=64).contains(&given.len()) && is_board_id(given);
        let client = if good { given.to_owned() } else { new_id() };
        let mut server = self.about["server"].clone();
        server["protocol"] = PROTOCOL.into();
        server["run"] = self.run.as_str().into();
        let extra = [
            ("v", raw(&PROTOCOL)),
            ("server", raw(&server)),
            ("client", raw(&client)),
            ("info", raw(self.about.get("info").unwrap_or(&json!({})))),
        ];
        let Some(one) = room.conns.get_mut(&conn) else { return };
        *one = Conn {
            client,
            follow,
            joined: true,
            readonly: msg["readonly"] == true,
            device: text(msg, "device").chars().take(32).collect(),
            ..Conn::default()
        };
        self.show(room, conn, &board, "init", msg, extra.into());
        self.tell_devices(room);
    }

    /// 换到这边连的页面（`lead`）在这之前自己选过白板：接着看那块，不跳到这边上次的。
    fn lead(&self, room: &mut Room, msg: &Value) {
        let board = text(msg, "board");
        if msg["lead"] == true && self.meta(board).is_some_and(|meta| trashed_at(&meta).is_none()) {
            room.shelf.select(board);
        }
    }

    /// 能不能打开；没有时按 `create` 新建。
    fn admit(&self, board: &str, create: &Value) -> Result<(), &'static str> {
        if !is_board_id(board) {
            return Err("board");
        }
        if self.kernel.heading(board).is_some() {
            return Ok(());
        }
        if create.is_null() {
            return Err("board");
        }
        self.kernel.open_board(board, Some(create)).map(|_| ()).map_err(|exc| {
            eprintln!("Host::admit：新建不了 {board}：{exc}");
            "create"
        })
    }

    fn go(&self, room: &mut Room, conn: u64, msg: &Value) {
        let board = text(msg, "board").to_owned();
        if let Err(reason) = self.admit(&board, &msg["create"]) {
            return self.say(room, conn, &json!({"t": "error", "reason": reason, "board": board}));
        }
        if let Some(one) = room.conns.get_mut(&conn) {
            one.readonly = msg["readonly"] == true;
        }
        self.show(room, conn, &board, "init", msg, Message::new());
    }

    /// 把连接移到 `board`，给它内容：接得上就只给漏掉的几步。`asked` 是网页发来的那一条。
    fn show(&self, room: &mut Room, conn: u64, board: &str, reply: &str, asked: &Value, mut msg: Message) {
        let Some(heading) = self.kernel.heading(board) else { return };
        let since = (reply == "init" && text(asked, "board") == board).then(|| asked["since"].as_u64()).flatten();
        let ops = since.and_then(|since| self.kernel.ops_since(board, parts(text(asked, "epoch")).0, since));
        match &ops {
            Some(ops) => msg.insert("ops", raw(&ops.iter().map(raw_op).collect::<Vec<_>>())),
            None => {
                let whole = self.kernel.snapshot(board).unwrap_or_default();
                let fields = serde_json::from_str::<HashMap<&str, &RawValue>>(&whole).unwrap_or_default();
                msg.insert("strokes", fields.get("strokes").map_or_else(|| raw(&[(); 0]), |one| (*one).to_owned()))
            }
        };
        let listed = self.listed(room);
        let devices = self.devices(room);
        let Some(one) = room.conns.get_mut(&conn) else { return };
        one.board = board.into();
        msg.insert("t", raw(if ops.is_some() { "sync" } else { reply }));
        msg.insert("board", raw(&heading["meta"]));
        msg.insert("seq", raw(&heading["seq"]));
        msg.insert("epoch", raw(&full_epoch(&heading)));
        msg.insert("locked", raw(&heading["locked"]));
        msg.insert("readonly", raw(&one.readonly));
        let write = !one.readonly;
        msg.insert("caps", raw(&json!({"write": write, "clear": write, "meta": write, "unlock": false})));
        if let Some(pending) = asked["pending"].as_array() {
            let (done, left): (Vec<_>, Vec<_>) =
                pending.iter().filter_map(Value::as_str).partition(|cid| self.kernel.knows(cid));
            msg.insert("applied", raw(&done));
            one.pending = left.into_iter().map(str::to_owned).collect();
        }
        if one.follow {
            msg.extend(listed);
            if reply == "init" {
                msg.insert("devices", raw(&devices));
                one.told = devices;
            }
        }
        if !room.unsaved.is_empty() {
            msg.insert("unsaved", raw(room.unsaved));
        }
        self.say(room, conn, &msg);
    }

    // ------------------------------------------------------------ 操作

    fn op(&self, room: &mut Room, conn: u64, msg: &Value) {
        let Some(one) = room.conns.get(&conn) else { return };
        let board = msg["board"].as_str().unwrap_or(&one.board).to_owned();
        let (cid, here) = (text(msg, "cid"), board == one.board);
        let mut op = msg["op"].clone();
        let mut ack =
            Message::from([("t", raw("ack")), ("cid", raw(&msg["cid"])), ("board", raw(&board)), ("seq", raw(&0))]);
        let touches = |key: &&str| op["meta"]["data"].get(*key).is_some();
        let protected = text(&op, "op") == "meta" && PROTECTED.iter().any(touches);
        let receipt = if one.readonly || protected {
            Receipt::Rejected { seq: 0, reason: "denied" }
        } else {
            if let (Some(layout), Some(op)) = (parts(text(msg, "epoch")).1, op.as_object_mut()) {
                op.insert("layout".into(), layout.into());
            }
            let before = if msg["base"].is_object() { msg["base"].to_string() } else { String::new() };
            self.kernel.apply(&board, cid, &op.to_string(), &before)
        };
        match receipt {
            Receipt::Rejected { reason, .. } => {
                eprintln!("Host::op：不收 {board} 上的 {}：{reason}", text(&op, "op"));
                ack.insert("rejected", raw(if reason == "missing" { "deleted" } else { reason }));
                return self.say(room, conn, &ack);
            }
            Receipt::Applied { seq, .. } => drop(ack.insert("seq", raw(&seq))),
            // 没有改动的留 0：别人的改动可能还在路上，报现在的 seq 网页会以为都收到了
            Receipt::Unchanged { .. } => {}
        }
        // 并进这一条的那几步：只认它自己编的，或者连上时说过由它来发的
        let mine = format!("{}-", one.client);
        let covers = msg["covers"].as_array().into_iter().flatten().filter_map(Value::as_str);
        let covers: Vec<_> = covers.filter(|cid| cid.starts_with(&mine) || one.pending.contains(*cid)).collect();
        self.kernel.covers(&board, &covers);
        let sent = sent_boxes(&op, &msg["base"]);
        if here && !sent.is_empty() {
            let ids: Vec<_> = sent.iter().map(|(id, _)| *id).collect();
            let mut now = self.kernel.strokes(&board, &ids);
            let now = sent.iter().map(|(id, sent)| (*id, *sent, now.remove(*id).unwrap_or_default()));
            let boxes: Map<_, _> = now
                .filter(|(_, sent, now)| sent.is_null() != now.is_null() || !same_box(sent, now))
                .map(|(id, _, now)| (id.to_owned(), now))
                .collect();
            if !boxes.is_empty() {
                ack.insert("boxes", raw(&boxes));
            }
        }
        // 它现在看的不是那块白板：和别人的字合并出来的结果不告诉它，它自己发的照旧
        self.spread(room, Some((conn, ack, here || sent.is_empty())));
    }

    /// 内核里发生的事告诉看着那块白板的。`source`：谁发来的、给它的回执、回执里带不带结果。
    fn spread(&self, room: &mut Room, source: Option<(u64, Message, bool)>) {
        let (mut done, mut reset) = (Vec::new(), BTreeSet::new());
        for event in self.kernel.take_events() {
            match event {
                Event::Changed(id, op) => done.push((id, op)),
                Event::Reset(id) => drop(reset.insert(id)),
                Event::Saved(..) | Event::Failed(..) => {} // flush 的返回值里都有
            }
        }
        let from = source.as_ref().map(|(conn, ..)| *conn);
        let src = from.and_then(|conn| room.conns.get(&conn)).map_or(String::new(), |conn| conn.client.clone());
        let messages: Vec<_> = done
            .iter()
            .map(|(id, op)| {
                (id, Message::from([("t", raw("op")), ("op", raw_op(op)), ("src", raw(&src)), ("board", raw(&**id))]))
            })
            .collect();
        for (id, msg) in &messages {
            for conn in self.looking(room, id).into_iter().filter(|conn| Some(*conn) != from) {
                self.say(room, conn, msg);
            }
        }
        if let Some((conn, mut ack, tell)) = source {
            if let Some((last, earlier)) = messages.split_last().filter(|_| tell) {
                earlier.iter().for_each(|(_, msg)| self.say(room, conn, msg));
                ack.insert("op", last.1["op"].clone());
            }
            self.say(room, conn, &ack);
        }
        for id in reset {
            self.reload(room, &id);
        }
    }

    fn looking(&self, room: &Room, board: &str) -> Vec<u64> {
        room.conns.iter().filter(|(_, conn)| conn.joined && conn.board == board).map(|(id, _)| *id).collect()
    }

    fn followers(&self, room: &Room) -> Vec<u64> {
        room.conns.iter().filter(|(_, conn)| conn.follow).map(|(id, _)| *id).collect()
    }

    /// 看着这块白板的都重取整块。
    fn reload(&self, room: &mut Room, board: &str) {
        for conn in self.looking(room, board) {
            self.show(room, conn, board, "switch", &Value::Null, Message::new());
        }
    }

    fn live(&self, room: &mut Room, conn: u64, mut msg: Value) {
        let Some(one) = room.conns.get(&conn).filter(|conn| !conn.readonly) else { return };
        msg["src"] = one.client.as_str().into();
        msg.as_object_mut().and_then(|msg| msg.remove("board"));
        for other in self.looking(room, &one.board.clone()).into_iter().filter(|other| *other != conn) {
            self.say(room, other, &msg);
        }
    }

    // ------------------------------------------------------------ 设备

    fn view(&self, room: &mut Room, conn: u64, msg: &Value) {
        let Some(one) = room.conns.get_mut(&conn).filter(|conn| conn.follow) else { return };
        if let Some(name) = msg["name"].as_str() {
            one.name = short(name, DEVICE_NAME);
        }
        let view = parse_view(&msg["view"]);
        if view.is_none() && !msg["view"].is_null() {
            return eprintln!("Host::view：看不懂的视野，不理：{}", msg["view"]);
        }
        one.view = view.unwrap_or_default();
        let editing = msg["editing"].as_str().filter(|id| !one.view.is_null() && is_thing_id(id));
        one.editing = editing.into();
        one.editing_until = (self.now)() + EDITING_TTL;
        self.tell_devices(room);
    }

    /// 太久没有消息的设备，放开它占着的文字框。它再报时又会占上。
    fn expire_editing(&self, room: &mut Room) {
        let now = (self.now)();
        for conn in room.conns.values_mut().filter(|conn| !conn.editing.is_null() && conn.editing_until <= now) {
            conn.editing = Value::Null;
        }
        self.tell_devices(room);
    }

    /// 开着白板的设备，按连上的先后；重名的从第二个起加编号。
    fn devices(&self, room: &Room) -> Value {
        let mut names: HashMap<&str, usize> = HashMap::new();
        let mut out = Vec::new();
        for (id, conn) in room.conns.iter().filter(|(_, conn)| conn.follow) {
            // 同一个页面重连：只留新的那条
            if room.conns.range(id + 1..).any(|(_, later)| later.follow && later.client == conn.client) {
                continue;
            }
            let ipad = conn.device == "ipad";
            let name = match (&*conn.name, ipad) {
                ("", true) => "iPad",
                ("", false) => "浏览器",
                (name, _) => name,
            };
            let count = names.entry(name).and_modify(|count| *count += 1).or_insert(1);
            let label = if *count == 1 { name.to_owned() } else { format!("{name} {count}") };
            let mut one = json!({"id": conn.client, "role": if ipad { "ipad" } else { "browser" }, "label": label});
            for (key, value) in [("view", &conn.view), ("editing", &conn.editing)] {
                if !value.is_null() {
                    one[key] = value.clone();
                }
            }
            out.push(one);
        }
        out.into()
    }

    fn tell_devices(&self, room: &mut Room) {
        let devices = self.devices(room);
        for conn in self.followers(room) {
            if let Some(one) = room.conns.get_mut(&conn).filter(|conn| conn.told != devices) {
                one.told = devices.clone();
                self.say(room, conn, &json!({"t": "devices", "devices": devices}));
            }
        }
    }

    // ------------------------------------------------------------ 白板库

    /// 全部白板，按界面上的先后。
    fn metas(&self, room: &Room) -> Vec<Value> {
        let Value::Object(all) = self.kernel.boards() else { return Vec::new() };
        let mut metas: Vec<_> = all.into_iter().map(|(_, meta)| meta).collect();
        room.shelf.sort(&mut metas);
        metas
    }

    fn listed(&self, room: &Room) -> Message {
        let mut metas = self.metas(room);
        let here = self.kept();
        for meta in &mut metas {
            // 原件还没从 Mac 传过来
            if meta["data"]["doc"].is_object() && !here.contains(id_of(meta)) {
                meta["absent"] = true.into();
            }
        }
        Message::from([("boards", raw(&metas)), ("folders", raw(&room.shelf.folders))])
    }

    fn meta(&self, board: &str) -> Option<Value> {
        self.kernel.heading(board).map(|mut heading| heading["meta"].take())
    }

    /// 改名、归类：不算改过内容。
    fn edit(&self, board: &str, patch: Value) -> bool {
        self.kernel.edit_meta(board, &patch, true).is_some()
    }

    /// 现在这一块没有了、进了回收站，就换成第一块还在用的；一块都没有就新建一块。返回有没有换。
    fn ensure_current(&self, room: &mut Room) -> bool {
        let live = |meta: &Value| trashed_at(meta).is_none();
        let metas = self.metas(room);
        if metas.iter().any(|meta| id_of(meta) == room.shelf.current && live(meta)) {
            return false;
        }
        match metas.iter().find(|meta| live(meta)) {
            Some(meta) => room.shelf.select(id_of(meta)),
            None => self.create(room, "board", ""),
        }
        true
    }

    fn create(&self, room: &mut Room, kind: &str, folder: &str) {
        let canvas = match kind {
            "note" => json!({"mode": "column", "width": NOTE_WIDTH}),
            _ => json!({"mode": "infinite"}),
        };
        let data = if room.shelf.has_folder(folder) { json!({"folder": folder}) } else { json!({}) };
        let id = new_id();
        match self.kernel.open_board(&id, Some(&json!({"canvas": canvas, "data": data}))) {
            Ok(_) => {
                room.shelf.put_front(&id);
                room.shelf.select(&id);
            }
            Err(exc) => eprintln!("Host::create：新建不了白板：{exc}"),
        }
    }

    /// 跟着的都换到现在这一块。
    fn switch(&self, room: &mut Room) {
        let current = room.shelf.current.clone();
        for conn in self.followers(room) {
            self.show(room, conn, &current, "switch", &Value::Null, Message::new());
        }
    }

    fn refresh(&self, room: &mut Room, conns: Vec<u64>) {
        let listed = self.listed(room);
        for conn in conns {
            let board = room.conns.get(&conn).and_then(|conn| self.meta(&conn.board));
            let mut msg = listed.clone();
            msg.insert("t", raw("boards"));
            msg.insert("board", raw(&board));
            self.say(room, conn, &msg);
        }
    }

    /// 整理白板库的那些消息。
    fn arrange(&self, room: &mut Room, conn: u64, kind: &str, msg: &Value) {
        if room.conns.get(&conn).is_none_or(|conn| conn.readonly) {
            return;
        }
        let board = text(msg, "board");
        let before = room.shelf.current.clone();
        let live = |id: &str| self.meta(id).is_some_and(|meta| trashed_at(&meta).is_none());
        let done = match kind {
            "sel" => {
                if live(board) {
                    room.shelf.select(board);
                }
                room.shelf.current != before
            }
            "newboard" => {
                self.create(room, text(msg, "kind"), &folder_name(msg.get("folder")));
                room.shelf.current != before
            }
            "delboard" => {
                let done = live(board) && self.edit(board, json!({"data": {"trashed": self.seconds()}}));
                self.ensure_current(room);
                done
            }
            "restore" => self.restore(room, board),
            "purge" => self.purge(room, board),
            "emptytrash" => {
                let trashed = self.metas(room).into_iter().filter(|meta| trashed_at(meta).is_some());
                trashed.fold(false, |sum, meta| self.purge(room, id_of(&meta)) | sum)
            }
            "duplicate" => self.duplicate(room, board).is_some(),
            "rename" => msg["name"].is_string() && self.edit(board, json!({"name": msg["name"]})),
            "folder" => {
                let folder = folder_name(msg.get("folder"));
                let to = if folder.is_empty() { Value::Null } else { folder.as_str().into() };
                let done = msg["folder"].is_string() && self.edit(board, json!({"data": {"folder": to}}));
                done && (room.shelf.add_folder(&folder) || done)
            }
            "order" => {
                let metas = self.metas(room);
                room.shelf.arrange(&msg["ids"], &metas)
            }
            "newfolder" => room.shelf.add_folder(&folder_name(msg.get("name"))),
            "delfolder" => self.refolder(room, &folder_name(msg.get("name")), None),
            "renamefolder" => self.refolder(room, &folder_name(msg.get("name")), Some(folder_name(msg.get("to")))),
            _ => return,
        };
        if room.shelf.current != before {
            self.switch(room);
        } else if done {
            let all = self.followers(room);
            self.refresh(room, all);
        } else if ["rename", "delfolder", "renamefolder"].contains(&kind) {
            self.refresh(room, vec![conn]); // 没改成：网页上显示的换回真正的名字
        }
    }

    /// 原来的文件夹删掉了就重新建一个。
    fn restore(&self, room: &mut Room, board: &str) -> bool {
        let Some(meta) = self.meta(board).filter(|meta| trashed_at(meta).is_some()) else { return false };
        let done = self.edit(board, json!({"data": {"trashed": null}}));
        if done {
            room.shelf.add_folder(&folder_of(&meta));
        }
        done
    }

    /// 彻底删掉回收站里的一块。
    fn purge(&self, room: &mut Room, board: &str) -> bool {
        let trashed = self.meta(board).is_some_and(|meta| trashed_at(&meta).is_some());
        let original = self.original(board); // 删了就查不到了
        if !trashed || !self.kernel.delete(board) {
            return false;
        }
        for conn in self.looking(room, board) {
            if room.conns.get(&conn).is_some_and(|conn| !conn.follow) {
                self.say(room, conn, &json!({"t": "deleted", "board": board}));
            }
        }
        room.shelf.forget(board);
        if let Some(original) = original {
            self.remove(original);
        }
        self.remove(self.thumb(board));
        self.ensure_current(room);
        true
    }

    fn duplicate(&self, room: &mut Room, board: &str) -> Option<()> {
        let whole: Value = serde_json::from_str(&self.kernel.snapshot(board)?).ok()?;
        let mut meta = whole["meta"].clone();
        if !whole["locked"].is_null() || trashed_at(&meta).is_some() {
            eprintln!("Host::duplicate：{board} 不能复制");
            return None;
        }
        let name: String = display_name(&meta).chars().take(NAME - COPY.chars().count()).collect();
        meta["name"] = format!("{}{COPY}", name.trim_end()).into();
        let id = new_id();
        Self::readdress(&mut meta, board, &id);
        let copied = self.kernel.open_board(&id, Some(&meta)).ok().flatten();
        copied.and_then(|_| self.kernel.replace(&id, &meta, whole["strokes"].as_array()?)).or_else(|| {
            eprintln!("Host::duplicate：{board} 没有复制成");
            self.kernel.delete(&id);
            None
        })?;
        self.copy_original(board, &id);
        if let Err(exc) = fs::copy(self.thumb(board), self.thumb(&id)) {
            if exc.kind() != std::io::ErrorKind::NotFound {
                eprintln!("Host::duplicate：复制不了 {board} 的缩略图：{exc}");
            }
        }
        let metas = self.metas(room);
        room.shelf.put_after(&id, board, &metas);
        Some(())
    }

    /// 文件夹改名（`to`）或者删掉，里面的白板跟着改；有没改成的，原来的文件夹留着。
    fn refolder(&self, room: &mut Room, name: &str, to: Option<String>) -> bool {
        let taken = to.as_ref().is_some_and(|to| to.is_empty() || to == name || room.shelf.has_folder(to));
        if taken || !room.shelf.has_folder(name) {
            return false;
        }
        let (mut moved, mut left) = (0, 0);
        for meta in self.metas(room).iter().filter(|meta| folder_of(meta) == name) {
            let trashed = trashed_at(meta).is_some();
            if trashed && to.is_none() {
                continue; // 留着原来的名字，恢复时文件夹重新建出来
            }
            if self.edit(id_of(meta), json!({"data": {"folder": to}})) {
                moved += 1;
            } else if !trashed {
                left += 1;
            }
        }
        if left > 0 {
            eprintln!("Host::refolder：{left} 块白板没有改成，留在原来的文件夹里");
            if moved == 0 {
                return false;
            }
        }
        let names = to.as_deref().into_iter().chain((left > 0).then_some(name)).collect::<Vec<_>>();
        room.shelf.change_folder(name, &names);
        true
    }

    fn seconds(&self) -> f64 {
        (self.now)() as f64 / 1000.0
    }

    /// 清掉在回收站里放了 30 天的。
    fn sweep(&self, room: &mut Room) {
        let now = self.seconds();
        if now - room.swept < SWEEP_EVERY {
            return;
        }
        room.swept = now;
        for meta in self.metas(room) {
            if trashed_at(&meta).is_some_and(|at| now - at >= TRASH_TTL) {
                self.purge(room, id_of(&meta));
            }
        }
    }

    // ------------------------------------------------------------ 存盘

    /// 和配对的 Mac 同步一轮（peer.rs）。`files` 是 0 时同步白板，否则去要缺的原件和图片，最多这么多个。
    /// 中间不占着连接，网页照常写。
    pub fn sync(&self, peer: &Peer, files: usize, ask: Ask) -> Result<Round, String> {
        let known: BTreeSet<String> =
            self.work(|room| self.metas(room).iter().map(|meta| id_of(meta).into()).collect());
        // 占着连接合：正好这时发来的操作，不会把合进来的当成自己的
        let join = |changes: &Changes, twice: &[Twice]| self.work(|_| self.kernel.join_once(changes, twice));
        let cover = |id: &str, cids: &[&str]| self.work(|_| self.kernel.covers(id, cids));
        let own = Own { kernel: &self.kernel, docs: &self.root.join("docs"), join: &join, cover: &cover };
        let round = if files > 0 { peer.files(&own, files, ask) } else { peer.sync(&own, ask) };
        if matches!(&round, Ok(round) if round.done + round.files == 0) {
            return round;
        }
        // 断在中间也一样：已经合进来的那几块要告诉网页
        self.work(|room| {
            let metas = self.metas(room);
            for meta in &metas {
                if trashed_at(meta).is_none() {
                    room.shelf.add_folder(&folder_of(meta));
                }
                if !known.contains(id_of(meta)) {
                    room.shelf.put_front(id_of(meta));
                }
            }
            let here: BTreeSet<&str> = metas.iter().map(id_of).collect();
            let gone: Vec<&String> = known.iter().filter(|id| !here.contains(id.as_str())).collect();
            for id in &gone {
                eprintln!("Host::sync：白板 {id} 在 Mac 上彻底删除了");
                room.shelf.forget(id);
            }
            let before = room.shelf.current.clone();
            self.ensure_current(room);
            if room.shelf.current != before {
                self.switch(room);
            } else {
                let conns = self.followers(room);
                self.refresh(room, conns);
            }
        });
        round
    }

    /// 存下所有改动，返回有没有都存下。写盘时不挡别的。隔一会儿就要调一次：到时候要做的事也在这里做。
    pub fn flush(&self) -> bool {
        let failed = self.kernel.flush();
        for (id, reason) in &failed {
            eprintln!("Host::flush：{id} 存不下：{reason}");
        }
        self.work(|room| {
            let shelf = room.shelf.save().inspect_err(|exc| eprintln!("Host::flush：library.json 存不下：{exc}"));
            let full = std::io::ErrorKind::StorageFull;
            let reason = match (&shelf, failed.is_empty()) {
                (Ok(()), true) => "",
                (Err(exc), _) if exc.kind() == full => "full",
                _ if failed.values().any(|reason| *reason == full.to_string()) => "full",
                _ => "error",
            };
            if room.unsaved != reason {
                room.unsaved = reason;
                let told = (!reason.is_empty()).then_some(reason);
                for conn in room.conns.iter().filter(|(_, conn)| conn.joined).map(|(id, _)| *id).collect::<Vec<_>>() {
                    self.say(room, conn, &json!({"t": "unsaved", "reason": told}));
                }
            }
            self.expire_editing(room);
            let before = room.shelf.current.clone();
            self.sweep(room);
            if room.shelf.current != before {
                self.switch(room);
            }
            reason.is_empty()
        })
    }

    // ------------------------------------------------------------ 网页的 HTTP 请求

    fn thumb(&self, board: &str) -> PathBuf {
        self.root.join("thumbs").join(format!("{board}.png"))
    }

    /// `path` 不带查询参数。这里没有的返回 404；307 的内容是另一个地址，去要那个。
    pub fn request(&self, method: &str, path: &str, body: &[u8]) -> Reply {
        let parts: Vec<_> = path.trim_matches('/').split('/').collect();
        match (method, &*parts) {
            ("GET", ["api", "boards"]) => {
                let room = self.room();
                let (boards, folders) = (self.metas(&room), &room.shelf.folders);
                reply(200, json!({"boards": boards, "folders": folders, "current": room.shelf.current}))
            }
            ("GET", ["api", "apps"]) => reply(200, json!({"apps": [], "ipad_home": null})),
            ("GET", ["api", "thumb", board]) if is_board_id(board) => {
                let drawn = |body| Reply { status: 200, kind: "image/png", body };
                // 忽略：还没有缩略图
                fs::read(self.thumb(board))
                    .ok()
                    .map(drawn)
                    .or_else(|| self.cover(board))
                    .unwrap_or_else(|| drawn(BLANK.into()))
            }
            ("POST", ["api", "thumb", board]) if self.meta(board).is_some() => {
                if !body.starts_with(b"\x89PNG") || body.len() > THUMB_BYTES {
                    return reply(400, json!({"error": "缩略图必须是 512 KB 以内的 PNG"}));
                }
                match disk::write_whole(&self.thumb(board), body) {
                    Ok(()) => reply(200, json!({"ok": true})),
                    Err(exc) => {
                        eprintln!("Host::request：存不下 {board} 的缩略图：{exc}");
                        reply(500, json!({"error": exc.to_string()}))
                    }
                }
            }
            ("POST", ["api", "board", board, "pages"]) => self.work(|room| {
                let ask: Value = serde_json::from_slice(body).unwrap_or_default();
                let page = ask["page"].as_u64().and_then(|page| usize::try_from(page).ok());
                let done = page.and_then(|page| self.kernel.edit_pages(board, text(&ask, "action"), page));
                match done {
                    Some(meta) => {
                        self.reload(room, board);
                        reply(200, json!({"board": meta}))
                    }
                    None => reply(400, json!({"error": "改不了这一页"})),
                }
            }),
            _ => self.files(method, &parts, body).unwrap_or_else(|| reply(404, json!({"error": "没有这个地址"}))),
        }
    }
}

/// 操作里带着改之前样子的那几个文字框：`(编号, 发来的样子)`，删掉的是 null。
fn sent_boxes<'a>(op: &'a Value, base: &'a Value) -> Vec<(&'a str, &'a Value)> {
    let boxes = base.as_object().into_iter().flatten().filter(|(_, one)| one["tool"] == "text");
    let strokes = op["strokes"].as_array();
    let gone = |id: &str| op["ids"].as_array().is_some_and(|ids| ids.iter().any(|one| one == id));
    boxes
        .filter_map(|(id, _)| {
            let sent = strokes.into_iter().flatten().find(|one| one["id"] == id.as_str());
            sent.or_else(|| gone(id).then_some(&Value::Null)).map(|sent| (id.as_str(), sent))
        })
        .collect()
}
