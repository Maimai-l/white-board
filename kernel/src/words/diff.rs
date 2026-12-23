//! 两份文字差在哪里：改得最少的改法（Myers）。
//!
//! 必须是最少的：没动过的字要是也「删了重打」，另一台正好删了那个字时它就又回来了。有的库自带的比法
//! 为了少分几段会这样做（Loro 默认就是），随机测试抓到过。

/// 在旧文字的 `at` 处删 `delete` 个、插进 `insert`。位置按 UTF-16 数。
#[derive(Debug, PartialEq)]
pub struct Step<'a> {
    pub at: usize,
    pub delete: usize,
    pub insert: &'a str,
}

/// 差这么多个字还没比完，就把中间整段换掉：要的时间和内存是它的平方。
const MOST: usize = 4000;

pub fn script<'a>(old: &str, new: &'a str) -> Vec<Step<'a>> {
    let (a, b): (Vec<char>, Vec<char>) = (old.chars().collect(), new.chars().collect());
    let head = a.iter().zip(&b).take_while(|(a, b)| a == b).count();
    let tail = a[head..].iter().rev().zip(b[head..].iter().rev()).take_while(|(a, b)| a == b).count();
    let (from, to) = (&a[head..a.len() - tail], &b[head..b.len() - tail]);
    let blocks = shortest(from, to).unwrap_or_else(|| vec![[0, from.len(), 0, to.len()]]);

    // 换算成 UTF-16 和字节的位置
    let place = |some: &[char], size: fn(&char) -> usize| -> Vec<usize> {
        let mut at = 0;
        std::iter::once(0)
            .chain(some.iter().map(|one| {
                at += size(one);
                at
            }))
            .collect()
    };
    let (units, bytes) = (place(&a, |one| one.len_utf16()), place(&b, |one| one.len_utf8()));
    let step = |[x, gone, y, came]: [usize; 4]| {
        let (x, y) = (x + head, y + head);
        Step { at: units[x], delete: units[x + gone] - units[x], insert: &new[bytes[y]..bytes[y + came]] }
    };
    blocks.into_iter().filter(|one| one[1] + one[3] > 0).map(step).collect()
}

/// `[旧的从哪里, 删几个, 新的从哪里, 插几个]`，按先后。差得太多返回 None。
fn shortest(old: &[char], new: &[char]) -> Option<Vec<[usize; 4]>> {
    let (n, m) = (old.len() as isize, new.len() as isize);
    let most = (old.len() + new.len()).min(MOST) as isize;
    let mut far = vec![0isize; 2 * most as usize + 3];
    let index = |k: isize| (k + most + 1) as usize;
    // 每一轮开始时 -d-1 到 d+1 的样子，用来倒着找回走法
    let mut rounds: Vec<Vec<isize>> = Vec::new();
    let down = |far: &dyn Fn(isize) -> isize, k: isize, d: isize| k == -d || (k != d && far(k - 1) < far(k + 1));
    'search: for d in 0.. {
        if d > most {
            return None;
        }
        rounds.push(far[index(-d - 1)..=index(d + 1)].to_vec());
        for k in (-d..=d).step_by(2) {
            let mut x = if down(&|k| far[index(k)], k, d) { far[index(k + 1)] } else { far[index(k - 1)] + 1 };
            while x < n && x - k < m && old[x as usize] == new[(x - k) as usize] {
                x += 1;
            }
            far[index(k)] = x;
            if x >= n && x - k >= m {
                break 'search;
            }
        }
    }
    let (mut x, mut y) = (n, m);
    let mut out: Vec<[usize; 4]> = Vec::new();
    for d in (1..rounds.len() as isize).rev() {
        let far = |k: isize| rounds[d as usize][(k + d + 1) as usize];
        let k = x - y;
        let insert = down(&far, k, d);
        let before = if insert { k + 1 } else { k - 1 };
        // 这一步：从 (x, y) 插一个或删一个
        (x, y) = (far(before), far(before) - before);
        let (gone, came) = (usize::from(!insert), usize::from(insert));
        match out.last_mut() {
            Some([next_x, delete, next_y, add]) if (*next_x, *next_y) == (x as usize + gone, y as usize + came) => {
                (*next_x, *next_y) = (x as usize, y as usize);
                *delete += gone;
                *add += came;
            }
            _ => out.push([x as usize, gone, y as usize, came]),
        }
    }
    out.reverse();
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn apply(old: &str, steps: &[Step]) -> String {
        let mut units: Vec<u16> = old.encode_utf16().collect();
        for step in steps.iter().rev() {
            units.splice(step.at..step.at + step.delete, step.insert.encode_utf16());
        }
        String::from_utf16(&units).unwrap()
    }

    /// 最少要动几个字：总字数减去两倍的最长公共子序列。
    fn fewest(a: &[char], b: &[char]) -> usize {
        let mut row = vec![0; b.len() + 1];
        for x in a {
            let mut corner = 0;
            for (j, y) in b.iter().enumerate() {
                let up = row[j + 1];
                row[j + 1] = if x == y { corner + 1 } else { up.max(row[j]) };
                corner = up;
            }
        }
        a.len() + b.len() - 2 * row[b.len()]
    }

    #[test]
    fn it_gives_the_new_text_with_the_fewest_changes() {
        let mut seed = 1u64;
        let mut next = |n: u64| {
            seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1_442_695_040_888_963_407);
            (seed >> 33) % n
        };
        for _ in 0..5000 {
            let mut some = || (0..next(9)).map(|_| ['a', '字', '😀'][next(3) as usize]).collect::<Vec<char>>();
            let (a, b) = (some(), some());
            let (old, new): (String, String) = (a.iter().collect(), b.iter().collect());
            let steps = script(&old, &new);
            assert_eq!(apply(&old, &steps), new);
            let gone = steps.iter().map(|one| {
                let units: Vec<u16> = old.encode_utf16().skip(one.at).take(one.delete).collect();
                String::from_utf16(&units).unwrap().chars().count() + one.insert.chars().count()
            });
            assert_eq!(gone.sum::<usize>(), fewest(&a, &b), "{old} → {new}：{steps:?}");
        }
    }

    #[test]
    fn text_with_nothing_in_common_is_replaced_whole() {
        let (old, new) = ("一".repeat(5000), "二".repeat(5000));
        assert_eq!(script(&old, &new), [Step { at: 0, delete: 5000, insert: &new }]);
    }
}
