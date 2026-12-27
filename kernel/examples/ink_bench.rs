//! 笔迹：量存盘大小、载入、一笔要多久、占多少内存。和放进合并库的比较见 README.zh-CN.md「笔迹为什么不放进库」。
//!
//!     cargo run --release --example ink_bench            # 5000 和 5 万笔
//!     cargo run --release --example ink_bench -- 1000    # 自己给笔数
//!
//! 时间取多次的中位数。内存数的是分配器手里还没还的字节。

use std::alloc::{GlobalAlloc, Layout, System};
use std::hint::black_box;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Instant;

use serde_json::{json, Value};
use whiteboard_kernel::board::{Board, Receipt};
use whiteboard_kernel::clock::{Clock, Stamp};
use whiteboard_kernel::disk;
use whiteboard_kernel::item::{Body, Item};
use whiteboard_kernel::meta::Meta;
use whiteboard_kernel::wire::Changes;
use whiteboard_kernel::{points, wbz};

struct Counting;
static LIVE: AtomicUsize = AtomicUsize::new(0);

// SAFETY：只转交给系统的分配器，另外记个数
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        LIVE.fetch_add(layout.size(), Ordering::Relaxed);
        System.alloc(layout)
    }
    unsafe fn dealloc(&self, at: *mut u8, layout: Layout) {
        LIVE.fetch_sub(layout.size(), Ordering::Relaxed);
        System.dealloc(at, layout)
    }
}
#[global_allocator]
static ALLOCATOR: Counting = Counting;

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> f64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as f64 / (1u64 << 53) as f64
    }
}

/// 像手写的一笔：8 到 88 个点，方向慢慢转，压感慢慢变。
fn ink(rng: &mut Rng, index: usize) -> Value {
    let count = 8 + (rng.next() * 80.0) as usize;
    let (mut x, mut y) = ((index % 60) as f64 * 14.0 + rng.next() * 6.0, (index / 60) as f64 * 24.0 + rng.next() * 6.0);
    let (mut angle, mut press) = (rng.next() * 6.3, 0.4);
    let mut flat = Vec::with_capacity(count * 3);
    for _ in 0..count {
        flat.extend([x, y, press]);
        angle += (rng.next() - 0.5) * 0.9;
        let step = 0.5 + rng.next() * 1.8;
        x += angle.cos() * step;
        y += angle.sin() * step;
        press = (press + (rng.next() - 0.5) * 0.08f64).clamp(0.05, 1.0);
    }
    let id = format!("{:x}{:08x}", (rng.next() * 4e9) as u64, index);
    json!({"id": id, "tool": "pen", "color": "#1b1b1f", "w": 3.0, "dev": "ipad-7f3a", "p": flat})
}

fn moved(one: &Value, by: f64) -> Value {
    let mut one = one.clone();
    for (i, n) in one["p"].as_array_mut().unwrap().iter_mut().enumerate() {
        if i % 3 != 2 {
            *n = json!(n.as_f64().unwrap() + by);
        }
    }
    one
}

/// 中位数，毫秒。
fn time<T>(times: usize, mut work: impl FnMut() -> T) -> f64 {
    let mut all: Vec<f64> = (0..times)
        .map(|_| {
            let start = Instant::now();
            black_box(work());
            start.elapsed().as_secs_f64() * 1000.0
        })
        .collect();
    all.sort_by(f64::total_cmp);
    all[all.len() / 2]
}

fn memory<T>(work: impl FnOnce() -> T) -> (T, f64) {
    let before = LIVE.load(Ordering::Relaxed);
    let made = work();
    (made, (LIVE.load(Ordering::Relaxed) as f64 - before as f64) / 1e6)
}

const COLUMNS: [&str; 15] = [
    "存盘 MB",
    "存盘 ms",
    "读文件，取出每一笔的点 ms",
    "内存 MB",
    "画一笔 µs",
    "找出对方缺的一笔 µs",
    "这一笔的消息 字节",
    "合进别人的一笔 µs",
    "接着存一笔 µs（不算写盘）",
    "接着存一笔 字节",
    "全部挪一次 ms",
    "挪 10 次后存盘 MB",
    "挪 10 次后读文件 ms",
    "擦掉一半后存盘 MB",
    "擦掉一半后读文件 ms",
];

/// 打开一块白板：读文件，按层叠顺序把每一笔的点解出来，可以画了。返回点数。
fn read(blob: &[u8]) -> usize {
    let board = disk::read(blob, "e".into()).unwrap().0;
    let points = |item: &&Arc<Item>| match &item.body {
        Body::Ink(ink) => points::decode(&ink.shape.value.points).unwrap().len(),
        Body::Text(_) | Body::Page(_) => 0,
    };
    board.shown().iter().map(points).sum()
}

fn measure(strokes: &[Value], extra: &[Value]) -> Vec<f64> {
    let now = 1_790_000_000_000;
    let mut clock = Clock::new(1);
    let mut board = Board::new("b", "e".into(), Meta::create(&json!({}), Stamp::from_ms(1, 1), 0.0).unwrap());
    let all = |kind: &str, some: &[Value]| json!({"op": kind, "strokes": some});
    board.apply("", &all("add", strokes), &Value::Null, &mut clock, now);
    // 历史只给网页补发用，满了就固定那么大；这里清掉，只量内容本身
    let blob = disk::whole(&board).0;
    let mut out = vec![blob.len() as f64 / 1e6, time(5, || disk::whole(&board).0), time(9, || read(&blob))];
    let (loaded, bytes) = memory(|| disk::read(&blob, "e".into()).unwrap().0);
    out.push(bytes);
    let mut board = loaded;
    let ops: Vec<Value> = extra.iter().map(|one| all("add", std::slice::from_ref(one))).collect();
    let (mut drawn, mut scanned, mut merged, mut size) = (Vec::new(), Vec::new(), Vec::new(), 0);
    let mut other = board.clone();
    for op in &ops {
        let have = board.have().clone();
        drawn.push(time(1, || {
            assert!(matches!(board.apply("", op, &Value::Null, &mut clock, now), Receipt::Applied { .. }))
        }));
        let mut blob = Vec::new();
        scanned.push(time(1, || blob = board.changes(&have).pack()));
        size = size.max(blob.len());
        merged.push(time(1, || other.merge(&Changes::unpack(&blob).unwrap(), &mut Clock::new(2), "x".into()).unwrap()));
    }
    board.take_unsaved();
    let mut added = 0;
    let saved = ops.iter().enumerate().map(|(index, op)| {
        let mut op = op.clone();
        op["strokes"][0]["id"] = json!(format!("again-{index}"));
        board.apply("", &op, &Value::Null, &mut clock, now);
        time(1, || added = added.max(disk::part(&board.take_unsaved()).len()))
    });
    let saved = saved.collect();
    for mut all in [drawn, scanned, merged, saved] {
        all.sort_by(f64::total_cmp);
        out.push(all[all.len() / 2] * 1000.0);
    }
    out.insert(6, size as f64);
    out.push(added as f64);
    let steps: Vec<Value> = (1..=10)
        .map(|n| all("update", &strokes.iter().map(|one| moved(one, f64::from(n))).collect::<Vec<_>>()))
        .collect();
    let mut next = steps.iter();
    out.push(time(10, || board.apply("", next.next().unwrap(), &Value::Null, &mut clock, now)));
    let blob = disk::whole(&board).0;
    out.extend([blob.len() as f64 / 1e6, time(5, || read(&blob))]);
    let half: Vec<&Value> = strokes.iter().step_by(2).map(|one| &one["id"]).collect();
    board.apply("", &json!({"op": "remove", "ids": half}), &Value::Null, &mut clock, now);
    let blob = disk::whole(&board).0;
    out.extend([blob.len() as f64 / 1e6, time(5, || read(&blob))]);
    out
}

fn bytes(one: &Value) -> Vec<u8> {
    points::encode(&one["p"].as_array().unwrap().iter().map(|n| n.as_f64().unwrap()).collect::<Vec<_>>()).unwrap()
}

fn main() {
    let counts: Vec<usize> = std::env::args().skip(1).map(|one| one.parse().expect("笔数")).collect();
    for count in if counts.is_empty() { vec![5000, 50_000] } else { counts } {
        let mut rng = Rng(0x9e37_79b9);
        let strokes: Vec<Value> = (0..count).map(|index| ink(&mut rng, index)).collect();
        let extra: Vec<Value> = (count..count + 201).map(|index| ink(&mut rng, index)).collect();
        let raw: usize = strokes.iter().map(|one| bytes(one).len()).sum();
        let mut board = Board::new("b", "e".into(), Meta::create(&json!({}), Stamp::from_ms(1, 1), 0.0).unwrap());
        board.apply("", &json!({"op": "add", "strokes": strokes}), &Value::Null, &mut Clock::new(1), 1);
        let file = wbz::export(&board).len();
        drop(board);
        println!("\n{count} 笔：点本身 {:.2} MB，现在的 .wbz {:.2} MB\n", raw as f64 / 1e6, file as f64 / 1e6);
        println!("| | |\n| --- | ---: |");
        for (name, n) in COLUMNS.iter().zip(measure(&strokes, &extra)) {
            println!("| {name} | {} |", if n >= 100.0 { format!("{n:.0}") } else { format!("{n:.2}") });
        }
    }
}
