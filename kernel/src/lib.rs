//! 白板的同步内核（原型）：内容、合并规则、存盘。Mac 和 iPad 用同一份，见 README.zh-CN.md。

pub mod board;
pub mod clock;
pub mod disk;
pub mod ffi;
pub mod host;
pub mod item;
pub mod kernel;
pub mod meta;
pub mod pages;
pub mod pdf;
pub mod peer;
pub mod points;
pub mod shelf;
pub mod things;
pub mod wbz;
pub mod wire;
pub mod words;
