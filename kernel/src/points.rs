//! 点列的编码，和 packages/inksync/inksync/codec.py 逐字节一样（.wbz 里存的就是它的 base64）。
//!
//! 内核里一直存编码后的字节：一个点三四个字节，而不是三个小数。所以坐标进来时就取到 1/8，
//! 和现在存盘时的精度相同。

pub const QUANT: f64 = 8.0;
const PRESSURE: f64 = 255.0;
/// 再大的坐标按 1/8 取整已经不准，当成坏数据（同 models.MAX_COORD）。
pub const LIMIT: f64 = 1e15;

pub fn put(out: &mut Vec<u8>, mut value: u64) {
    while value >= 0x80 {
        out.push(value as u8 | 0x80);
        value >>= 7;
    }
    out.push(value as u8);
}

pub fn put_signed(out: &mut Vec<u8>, value: i64) {
    put(out, ((value << 1) ^ (value >> 63)) as u64);
}

pub fn get(data: &mut &[u8]) -> Option<u64> {
    let (mut result, mut shift) = (0u64, 0);
    loop {
        let (&byte, rest) = data.split_first()?;
        *data = rest;
        if shift == 63 && byte > 1 {
            return None;
        }
        result |= u64::from(byte & 0x7f) << shift;
        if byte & 0x80 == 0 {
            return Some(result);
        }
        shift += 7;
        if shift > 63 {
            return None;
        }
    }
}

pub fn get_signed(data: &mut &[u8]) -> Option<i64> {
    let raw = get(data)?;
    Some((raw >> 1) as i64 ^ -((raw & 1) as i64))
}

/// 坐标取到 1/8。Python 的 round 逢半取偶，这里也是。
pub fn quantize(value: f64) -> Option<i64> {
    (value.abs() <= LIMIT).then(|| (value * QUANT).round_ties_even() as i64)
}

/// `[x, y, 压感, ...]` 编码；长度不是 3 的倍数、没有点、有坏数时返回 None。
pub fn encode(flat: &[f64]) -> Option<Vec<u8>> {
    if flat.is_empty() || !flat.len().is_multiple_of(3) {
        return None;
    }
    let mut out = Vec::with_capacity(flat.len() + 4);
    put(&mut out, (flat.len() / 3) as u64);
    let (mut last_x, mut last_y) = (0, 0);
    for point in flat.chunks_exact(3) {
        let (x, y) = (quantize(point[0])?, quantize(point[1])?);
        put_signed(&mut out, x - last_x);
        put_signed(&mut out, y - last_y);
        (last_x, last_y) = (x, y);
        if !point[2].is_finite() {
            return None;
        }
        out.push((point[2].clamp(0.0, 1.0) * PRESSURE).round_ties_even() as u8);
    }
    Some(out)
}

/// 第一个点，单位 1/8。
pub fn first(data: &[u8]) -> Option<(i64, i64)> {
    let mut rest = data;
    get(&mut rest)?;
    Some((get_signed(&mut rest)?, get_signed(&mut rest)?))
}

/// 上下的正中，单位 1/8。
pub fn middle(data: &[u8]) -> f64 {
    let flat = decode(data).unwrap_or_default();
    let ends = flat.chunks_exact(3).fold((f64::MAX, f64::MIN), |(a, b), one| (a.min(one[1]), b.max(one[1])));
    (ends.0 + ends.1) / 2.0 * QUANT
}

/// 整笔挪 `(dx, dy)`（单位 1/8）：别的点记的都是和前一点的差，只改第一个。
pub fn shifted(data: &[u8], (dx, dy): (i64, i64)) -> Option<Vec<u8>> {
    let mut rest = data;
    let (count, x, y) = (get(&mut rest)?, get_signed(&mut rest)?, get_signed(&mut rest)?);
    let mut out = Vec::with_capacity(data.len() + 4);
    put(&mut out, count);
    put_signed(&mut out, x.checked_add(dx)?);
    put_signed(&mut out, y.checked_add(dy)?);
    out.extend_from_slice(rest);
    Some(out)
}

pub fn decode(data: &[u8]) -> Option<Vec<f64>> {
    let mut rest = data;
    let count = get(&mut rest)? as usize;
    if count > rest.len() {
        return None;
    }
    let mut out = Vec::with_capacity(count * 3);
    let (mut x, mut y) = (0i64, 0i64);
    for _ in 0..count {
        x = x.checked_add(get_signed(&mut rest)?)?;
        y = y.checked_add(get_signed(&mut rest)?)?;
        let (&pressure, after) = rest.split_first()?;
        rest = after;
        out.extend([x as f64 / QUANT, y as f64 / QUANT, f64::from(pressure) / PRESSURE]);
    }
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_what_python_wrote() {
        // tests/fixtures/compat/expected.json 里的 s-pen
        use base64::Engine;
        let flat = [0.0, 0.0, 0.5019607843137255, 10.25, -3.5, 0.6196078431372549, 20.5, 4.75, 1.0];
        let bytes = encode(&flat).unwrap();
        assert_eq!(base64::engine::general_purpose::STANDARD.encode(&bytes), "AwAAgKQBN56kAYQB/w==");
        assert_eq!(decode(&bytes).unwrap(), flat);
    }

    #[test]
    fn halves_round_to_even_and_bad_numbers_are_refused() {
        assert_eq!((quantize(0.0625), quantize(0.1875), quantize(-0.0625)), (Some(0), Some(2), Some(0)));
        assert_eq!(encode(&[f64::NAN, 0.0, 0.0]), None);
        assert_eq!(encode(&[0.0, f64::INFINITY, 0.0]), None);
        assert_eq!(encode(&[0.0, 0.0]), None);
        assert_eq!(decode(&[5, 0, 0]), None);
        for value in [i64::MIN, -1, 0, 1, i64::MAX] {
            let mut out = Vec::new();
            put_signed(&mut out, value);
            assert_eq!(get_signed(&mut &out[..]), Some(value));
        }
    }
}
