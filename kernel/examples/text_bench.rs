//! 文字框：一个字一个字打出来之后有多大、打一个字要多久、合一次要多久。两个库各跑一遍：
//!
//!     cargo run --release --example text_bench
//!     cargo run --release --example text_bench --no-default-features --features yrs

use std::hint::black_box;
use std::time::Instant;

use serde_json::{json, Value};
use whiteboard_kernel::board::Board;
use whiteboard_kernel::clock::{Clock, Have, Stamp};
use whiteboard_kernel::meta::Meta;
use whiteboard_kernel::wire::Changes;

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

fn main() {
    println!("\n| 文字框 | 有几个字 | 内核里的一份 字节 | 打一个字 µs | 两台都改了，合一次 µs |\n| --- | ---: | ---: | ---: | ---: |");
    for count in [100, 1000, 5000] {
        let mut clock = Clock::new(7);
        let mut board = Board::new("b", "e".into(), Meta::create(&json!({}), Stamp::from_ms(1, 1), 0.0).unwrap());
        let one = json!({"id": "t", "tool": "text", "color": "#000000", "w": 1.0, "dev": "", "fs": 18.0, "x": "",
            "p": [0.0, 0.0, 0.0, 200.0, 40.0, 0.0]});
        board.apply("", &json!({"op": "add", "strokes": [one]}), &Value::Null, &mut clock, 1);
        let mut seed = 3u64;
        let mut type_one = |board: &mut Board, clock: &mut Clock, i: usize| {
            seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1_442_695_040_888_963_407);
            let letter = char::from_u32(0x4e00 + (seed >> 33) as u32 % 3000).unwrap().to_string();
            board.apply(
                "",
                &json!({"op": "splice", "id": "t", "at": i, "del": 0, "ins": letter}),
                &Value::Null,
                clock,
                2,
            )
        };
        (0..count).for_each(|i| drop(type_one(&mut board, &mut clock, i)));
        let mut other = board.clone();
        let mut i = count;
        let each = time(51, || {
            i += 1;
            type_one(&mut board, &mut clock, i - 1)
        });
        let mut theirs = Clock::new(9);
        theirs.observe(other.latest());
        let mut merges: Vec<f64> = (0..51)
            .map(|_| {
                type_one(&mut other, &mut theirs, 0);
                let blob = other.changes(&Have::default()).pack();
                time(1, || board.merge(&Changes::unpack(&blob).unwrap(), &mut clock, "x".into()).unwrap())
            })
            .collect();
        merges.sort_by(f64::total_cmp);
        let merge = merges[25];
        let size = board.changes(&Have::default()).pack().len();
        println!("| 一个字一个字打 | {count} | {size} | {:.0} | {:.0} |", each * 1000.0, merge * 1000.0);
    }
}
