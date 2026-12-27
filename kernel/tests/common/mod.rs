//! 几台设备，每台一块自己的板。没有网络：谁把什么送给谁由测试决定。
#![allow(dead_code)]

use serde_json::{json, Value};
use whiteboard_kernel::board::{Board, Merged, Receipt};
use whiteboard_kernel::clock::{Clock, Have, Stamp};
use whiteboard_kernel::disk;
use whiteboard_kernel::kernel::snapshot_json;
use whiteboard_kernel::meta::Meta;
use whiteboard_kernel::wire::Changes;

pub struct Device {
    pub board: Board,
    pub clock: Clock,
    /// 这台设备的钟，毫秒
    pub now: u64,
}

pub fn made() -> Meta {
    Meta::create(&json!({"name": "板"}), Stamp::from_ms(1, 1), 0.001).unwrap()
}

impl Device {
    pub fn new(replica: u64, now: u64) -> Device {
        let mut device = Device { board: Board::new("b", "e".into(), made()), clock: Clock::new(replica), now };
        device.clock.observe(device.board.latest());
        device
    }

    pub fn apply(&mut self, op: Value) -> Receipt {
        self.now += 1;
        self.board.apply("", &op, &Value::Null, &mut self.clock, self.now)
    }

    pub fn did(&mut self, op: Value) -> &mut Self {
        let receipt = self.apply(op.clone());
        assert!(matches!(receipt, Receipt::Applied { .. }), "{op} 得到 {receipt:?}");
        self
    }

    pub fn write(&mut self, words: &str) -> &mut Self {
        let mut one = self.shown("t").unwrap();
        one["x"] = json!(words);
        self.did(json!({"op": "update", "strokes": [one]}))
    }

    pub fn delete_board(&mut self) {
        self.now += 1;
        self.board.delete(&mut self.clock, self.now);
    }

    pub fn missing(&self, from: &Have) -> Vec<u8> {
        self.board.changes(from).pack()
    }

    pub fn merge(&mut self, blob: &[u8]) -> Merged {
        self.board.merge(&Changes::unpack(blob).unwrap(), &mut self.clock, "r".into()).unwrap()
    }

    pub fn pull(&mut self, other: &Device) -> Merged {
        self.merge(&other.missing(self.board.have()))
    }

    /// 存盘再打开，换一个号。
    pub fn restart(&mut self, replica: u64) {
        self.board = disk::read(&disk::whole(&self.board).0, "e2".into()).unwrap().0;
        self.clock = Clock::new(replica);
        self.clock.observe(self.board.latest());
    }

    pub fn snapshot(&self) -> Value {
        serde_json::from_str(&snapshot_json(&self.board)).unwrap()
    }

    pub fn shown(&self, id: &str) -> Option<Value> {
        self.snapshot()["strokes"].as_array().unwrap().iter().find(|one| one["id"] == id).cloned()
    }

    pub fn words(&self, id: &str) -> String {
        self.shown(id).map_or("（没有了）".into(), |one| one["x"].as_str().unwrap().into())
    }
}

/// 两台互相送一遍。之后必须一样，而且再送一遍什么都不变。
pub fn sync(a: &mut Device, b: &mut Device) {
    a.pull(b);
    b.pull(a);
    assert_eq!(content(a), content(b));
    assert!(a.board.changes(b.board.have()).is_empty() && b.board.changes(a.board.have()).is_empty());
    let everything = b.missing(&Have::default());
    assert!(!a.merge(&everything).changed);
}

pub fn content(device: &Device) -> (Value, Value, bool) {
    let mut all = device.snapshot();
    (all["meta"].take(), all["strokes"].take(), device.board.alive())
}

pub fn stroke(id: &str, x: f64) -> Value {
    json!({"id": id, "tool": "pen", "color": "#112233", "w": 3.0, "dev": "",
           "p": [x, 0.0, 1.0, x + 10.0, 5.0, 1.0, x + 20.0, 0.0, 1.0]})
}

pub fn text(id: &str, words: &str) -> Value {
    json!({"id": id, "tool": "text", "color": "#112233", "w": 1.0, "dev": "", "fs": 18.0, "x": words,
           "p": [0.0, 0.0, 0.0, 200.0, 40.0, 0.0]})
}

pub fn add(strokes: &[Value]) -> Value {
    json!({"op": "add", "strokes": strokes})
}

pub fn update(strokes: &[Value]) -> Value {
    json!({"op": "update", "strokes": strokes})
}

pub fn remove(id: &str) -> Value {
    json!({"op": "remove", "ids": [id]})
}

/// 改掉几个字段。
pub fn with(mut one: Value, fields: Value) -> Value {
    for (key, value) in fields.as_object().unwrap() {
        one[key] = value.clone();
    }
    one
}
