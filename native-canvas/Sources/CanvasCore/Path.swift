import Foundation

/// 笔走过的路径：手写的点平滑、连成曲线、两头收尖。stroke.js 的 inkPath、taper 的移植，常数同名，为什么这样取写在那边。
extension Outline {
    typealias Windows = [(weights: [Double], total: Double)]

    static let place: Windows = [
        ([1], 1), ([2, 1], 4), ([6, 4, 1], 16), ([58, 38, 6, -3], 140), ([26, 22, 10, -1, -2], 84),
        ([148, 124, 61, 4, -9, -2], 504),
    ]
    static let weight: Windows = [
        ([1], 1), ([2, 1], 4), ([6, 4, 1], 16), ([20, 15, 6, 1], 64), ([70, 56, 28, 8, 1], 256),
        ([252, 210, 120, 45, 10, 1], 1024), ([924, 792, 495, 220, 66, 12, 1], 4096),
    ]
    static let bend = 0.2
    static let veer = 0.2
    static let mostSteps = 8
    static let startTaper = 1.5
    static let endTaper = 2.4
    static let startTip = 0.6
    static let endTip = 0.65
    static let taperStep = 0.4
    static let tap = 1.5
    static let short = 4.0
    static let dot = 0.9

    static func length(_ v: Point) -> Double { (v.x * v.x + v.y * v.y).squareRoot() }

    /// 起笔的抖动去掉。
    static func samples(_ stroke: [InkPoint], radius: (Double) -> Double) -> [Knot] {
        var raw = [Knot]()
        raw.reserveCapacity(stroke.count)
        for (i, p) in stroke.enumerated() {
            let r = radius(p.pressure)
            if raw.count == 1 && i + 1 < stroke.count {
                let d = p.at - raw[0].at
                if d.x * d.x + d.y * d.y < startNoise * startNoise {
                    raw[0].radius = max(raw[0].radius, r)
                    continue
                }
            }
            raw.append(Knot(at: p.at, radius: r))
        }
        return raw
    }

    /// 形状识别画的图形：每个点和前后两个点按 1:2:1 平均，最多挪 maxNudge。
    static func evenPath(_ raw: [Knot]) -> [Knot] {
        raw.indices.map { i in
            guard i > 0, i + 1 < raw.count else { return raw[i] }
            let a = raw[i - 1], b = raw[i], c = raw[i + 1]
            return Knot(at: nudged(b.at, (a.at - b.at * 2 + c.at) / 4), radius: (a.radius + 2 * b.radius + c.radius) / 4)
        }
    }

    static func nudged(_ at: Point, _ d: Point) -> Point {
        let far = length(d)
        return at + d * min(1, maxNudge / (far == 0 ? 1 : far))
    }

    static func smoothed(_ raw: [Knot], _ i: Int) -> Knot {
        let near = min(i, raw.count - 1 - i)
        let (p, whole) = place[min(place.count - 1, near)]
        var at = raw[i].at * p[0]
        for j in 1..<max(1, p.count) { at += (raw[i - j].at + raw[i + j].at) * p[j] }
        let (w, total) = weight[min(weight.count - 1, near)]
        var r = raw[i].radius * w[0]
        for j in 1..<max(1, w.count) { r += (raw[i - j].radius + raw[i + j].radius) * w[j] }
        return Knot(at: nudged(raw[i].at, at / whole - raw[i].at), radius: r / total)
    }

    /// 曲线经过 b 时每走一个单位长度挪多少。
    static func heading(_ a: Point, _ b: Point, _ c: Point) -> Point {
        let p = b - a, q = c - b, lp = length(p), lq = length(q)
        if lp == 0 || lq == 0 { return Point(0, 0) }
        let slow = (1 + (p.x * q.x + p.y * q.y) / (lp * lq)) / 2
        return p * (slow * slow * lq / (lp * (lp + lq))) + q * (slow * slow * lp / (lq * (lp + lq)))
    }

    /// 平滑以后连成曲线。dense：离起点、终点多远以内点至少隔多密，收尖用。
    static func inkPath(_ raw: [Knot], _ dense: (start: Double, end: Double, step: Double)? = nil) -> [Knot] {
        let n = raw.count
        if n < 2 || (n < 3 && dense == nil) { return raw }
        let at = raw.indices.map { smoothed(raw, $0) }
        var left = Double.infinity
        if let dense = dense, dense.end > 0 {
            left = 0
            for i in 0..<(n - 1) { left += length(at[i + 1].at - at[i].at) }
        }
        var out = [at[0]], gone = 0.0
        for i in 0..<(n - 1) {
            let a = at[i], b = at[i + 1], d = b.at - a.at, dr = b.radius - a.radius, far = length(d)
            let first = i == 0, last = i + 2 == n
            let u = first ? d : heading(at[i - 1].at, a.at, b.at) * far
            let ur = first ? dr : (b.radius - at[i - 1].radius) / 2
            let v = last ? d : heading(a.at, b.at, at[i + 2].at) * far
            let vr = last ? dr : (at[i + 2].radius - a.radius) / 2
            let off = length(u - d), end = length(v - d), turn = off + end + max(off, end)
            left -= far
            var gap = Double.infinity
            if let dense = dense, gone < dense.start || left < dense.end { gap = dense.step }
            gone += far
            var steps = 1
            while steps < mostSteps
                && (2 * turn > bend * Double(steps * steps) || off + end > veer * far * Double(steps) || far > gap * Double(steps))
            { steps += 1 }
            for k in 1..<max(1, steps) {
                let t = Double(k) / Double(steps), s = 1 - t
                let on = t * t * (3 - 2 * t), lead = t * s * s, lag = t * t * s
                out.append(Knot(at: a.at + d * on + u * lead - v * lag, radius: a.radius + dr * on + ur * lead - vr * lag))
            }
            out.append(b)
        }
        return out
    }

    /// 起笔、收笔收尖：收到线宽的 startTip、endTip 倍，本来就没有这么粗的不再收。
    static func taper(_ path: [Knot], _ w: Double, start: Bool, end: Bool, whole: Bool) -> [Knot] {
        var along = [0.0]
        for i in 1..<max(1, path.count) { along.append(along[i - 1] + length(path[i].at - path[i - 1].at)) }
        let total = along[along.count - 1], full = whole ? max(0, min(1, (total / w - tap) / (short - tap))) : 1
        let least = w / 2 * dot * (1 - full)
        func ease(_ tip: Double, _ r: Double, _ x: Double) -> Double {
            let thinnest = tip * w / 2
            return x >= 1 || r <= thinnest ? r : thinnest + (r - thinnest) * x * (2 - x)
        }
        return path.indices.map { i in
            let r = path[i].radius
            var thin = r
            if start { thin = ease(startTip, r, along[i] / (startTaper * w)) }
            if end { thin = min(thin, ease(endTip, r, (total - along[i]) / (endTaper * w))) }
            return Knot(at: path[i].at, radius: max(r + (thin - r) * full, least))
        }
    }
}
