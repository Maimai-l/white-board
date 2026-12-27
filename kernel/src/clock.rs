//! 谁先谁后。
//!
//! 每次改动盖一个 [`Stamp`]。时间取「本机时钟」和「见过的最大时间 + 1」里大的那个，所以看过别人的改动
//! 之后再改，一定排在后面，和两台的时钟差多少无关；互相没见过的才比时钟。

use std::collections::BTreeSet;

use serde_json::{json, Value};
use smallvec::SmallVec;

/// 时间里低 16 位是同一毫秒内的计数。
const TICKS: u32 = 16;
/// 再大的不收：一条坏消息不能把时间推到头，让后面的改动没有号可用。
pub const MAX_TIME: u64 = 1 << 62;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Stamp {
    pub time: u64,
    /// 这一次打开白板库用的号。每次打开换一个新的随机号：从备份恢复、断电丢了最后几笔之后，
    /// 不会把同一个号用在两样不同的改动上。最高位总是 0：最高位是 1 的留给文字的第一份内容（words::seed）。
    pub replica: u64,
}

impl Stamp {
    pub fn from_ms(ms: u64, replica: u64) -> Self {
        Stamp { time: ms.min(MAX_TIME >> (TICKS + 1)) << TICKS, replica }
    }
}

/// 每个号见到哪里为止：`{号: 时间}`，按号排序。一笔通常只有一个号改过。
#[derive(Clone, Debug, Default, PartialEq, Eq, Hash)]
pub struct Dots(SmallVec<[Stamp; 1]>);

impl Dots {
    pub fn of(at: Stamp) -> Self {
        let mut dots = Dots::default();
        dots.raise(at);
        dots
    }

    pub fn get(&self, replica: u64) -> u64 {
        self.0.iter().find(|one| one.replica == replica).map_or(0, |one| one.time)
    }

    pub fn raise(&mut self, at: Stamp) -> bool {
        match self.0.binary_search_by_key(&at.replica, |one| one.replica) {
            Ok(i) if self.0[i].time >= at.time => false,
            Ok(i) => {
                self.0[i].time = at.time;
                true
            }
            Err(_) if at.time == 0 => false,
            Err(i) => {
                self.0.insert(i, at);
                true
            }
        }
    }

    /// 每个号取大的。和谁先合、合几次没有关系。
    pub fn join(&mut self, other: &Dots) -> bool {
        other.0.iter().fold(false, |changed, one| self.raise(*one) | changed)
    }

    /// `other` 里的都见过了。
    pub fn covers(&self, other: &Dots) -> bool {
        other.0.iter().all(|one| self.get(one.replica) >= one.time)
    }

    pub fn iter(&self) -> impl Iterator<Item = &Stamp> {
        self.0.iter()
    }

    pub fn len(&self) -> usize {
        self.0.len()
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn latest(&self) -> u64 {
        self.0.iter().map(|one| one.time).max().unwrap_or(0)
    }
}

/// 一块白板上见过哪些改动。
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Have {
    /// 每个号到这里为止的全都有
    pub upto: Dots,
    /// 中间缺着几段、单独先到的：哪样东西（元数据的 id 是空的）上的哪次改动。发它的那台可能断电丢了那几笔，
    /// 再也补不齐，所以要记着，不然每次同步都会当成缺的再送一遍。平时是空的
    pub loose: BTreeSet<(Box<str>, Stamp)>,
}

impl Have {
    pub fn of(upto: Dots) -> Self {
        Have { upto, loose: BTreeSet::new() }
    }

    fn has(&self, id: &str, at: &Stamp) -> bool {
        self.upto.get(at.replica) >= at.time || (!self.loose.is_empty() && self.loose.contains(&(id.into(), *at)))
    }

    /// `other` 见过的这里都见过：对方是 `other` 时，这边什么都不缺。
    pub fn includes(&self, other: &Have) -> bool {
        self.upto.covers(&other.upto) && other.loose.iter().all(|(id, at)| self.has(id, at))
    }

    /// 比 `old` 多出来的，和 `old` 合在一起就是现在这份。
    pub fn since(&self, old: &Have) -> Have {
        let mut upto = Dots::default();
        for at in self.upto.iter().filter(|at| old.upto.get(at.replica) < at.time) {
            upto.raise(*at);
        }
        Have { upto, loose: self.loose.difference(&old.loose).cloned().collect() }
    }

    /// 写进文件头的样子。
    pub fn json(&self) -> Value {
        let upto: Vec<_> = self.upto.iter().map(|at| (at.replica, at.time)).collect();
        let loose: Vec<_> = self.loose.iter().map(|(id, at)| (&**id, at.replica, at.time)).collect();
        json!([upto, loose])
    }

    pub fn parse(raw: &Value) -> Option<Have> {
        let [upto, loose] = raw.as_array()?.as_slice() else { return None };
        let stamp = |replica: &Value, time: &Value| {
            let time = time.as_u64().filter(|time| *time <= MAX_TIME)?;
            Some(Stamp { time, replica: replica.as_u64()? })
        };
        let mut have = Have::default();
        for one in upto.as_array()? {
            let [replica, time] = one.as_array()?.as_slice() else { return None };
            have.upto.raise(stamp(replica, time)?);
        }
        for one in loose.as_array()? {
            let [id, replica, time] = one.as_array()?.as_slice() else { return None };
            have.loose.insert((id.as_str()?.into(), stamp(replica, time)?));
        }
        Some(have)
    }

    /// 这样东西上的这些改动都见过了。
    pub fn covers(&self, id: &str, log: &Dots) -> bool {
        log.iter().all(|at| self.has(id, at))
    }

    /// 单独见过这样东西现在的样子。
    pub fn note(&mut self, id: &str, log: &Dots) {
        for at in log.iter() {
            if !self.has(id, at) {
                self.loose.insert((id.into(), *at));
            }
        }
    }

    /// 两边见过的合在一起。
    pub fn join(&mut self, other: &Have) -> bool {
        let before = self.clone();
        self.upto.join(&other.upto);
        self.loose.extend(other.loose.iter().cloned());
        self.tidy();
        *self != before
    }

    fn tidy(&mut self) {
        let upto = &self.upto;
        self.loose.retain(|(_, at)| upto.get(at.replica) < at.time);
    }

    /// 收到了一段：`from` 是发的人以为这边有的，`to` 是他有的，`logs` 是送来的每样东西上的改动。
    pub fn receive<'a>(&mut self, from: &Have, to: &Have, logs: impl Iterator<Item = (&'a str, &'a Dots)>) -> bool {
        let before = self.clone();
        for end in to.upto.iter() {
            // 他没送的是以为这边有的：到 from 为止的，和单独先到的那几样。都有才算接得上
            let mut skipped = from.loose.iter().filter(|(_, at)| at.replica == end.replica && at.time <= end.time);
            if before.upto.get(end.replica) >= from.upto.get(end.replica) && skipped.all(|(id, at)| before.has(id, at))
            {
                self.upto.raise(*end);
            }
        }
        logs.for_each(|(id, log)| self.note(id, log));
        self.tidy();
        *self != before
    }
}

/// 一台设备上发号的地方。
#[derive(Clone, Debug)]
pub struct Clock {
    pub replica: u64,
    last: u64,
}

impl Clock {
    pub fn new(replica: u64) -> Self {
        Clock { replica, last: 0 }
    }

    pub fn tick(&mut self, now_ms: u64) -> Stamp {
        let now = Stamp::from_ms(now_ms, self.replica).time;
        self.last = now.max(self.last + 1);
        Stamp { time: self.last, replica: self.replica }
    }

    /// 收到了别人的改动：之后发的号都在它后面。
    pub fn observe(&mut self, time: u64) {
        self.last = self.last.max(time);
    }
}

/// 单独一个值，后改的留下。盖章一样、值不一样（只可能来自两份不同的导入）时按值比，两边选得一样。
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Reg<T> {
    pub at: Stamp,
    pub value: T,
}

impl<T: Ord + Clone> Reg<T> {
    pub fn new(at: Stamp, value: T) -> Self {
        Reg { at, value }
    }

    pub fn set(&mut self, at: Stamp, value: T) -> bool {
        if self.value == value {
            return false;
        }
        *self = Reg { at, value };
        true
    }

    pub fn join(&mut self, other: &Reg<T>) -> bool {
        if (other.at, &other.value) <= (self.at, &self.value) {
            return false;
        }
        *self = other.clone();
        true
    }
}

/// 能排序的小数。白板里没有 NaN 和无穷大，进来时就拒掉了。
#[derive(Clone, Copy, Debug, Default)]
pub struct Num(pub f64);

impl PartialEq for Num {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other).is_eq()
    }
}
impl Eq for Num {}
impl PartialOrd for Num {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}
impl Ord for Num {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        self.0.total_cmp(&other.0)
    }
}
