import Foundation

/// 采样点隔得很远的一笔怎么连成曲线：stroke.js 里「采样稀的笔画」那一节的移植，常数同名，为什么这样取写在那边。
extension Outline {
    static let sparseLoose = 0.03
    static let sparseNudge = 0.2
    static let sparseCorner = -0.42261826174069944
    static let hook = 0.6
    static let mostHook = 2.0
    static let hookTurn = 0.3420201433256687
    static let sparseSteps = 100

    static func straightness(_ a: Point, _ b: Point, _ c: Point) -> Double {
        let p = b - a, q = c - b
        let long = ((p.x * p.x + p.y * p.y) * (q.x * q.x + q.y * q.y)).squareRoot()
        return (p.x * q.x + p.y * q.y) / (long == 0 ? 1 : long)
    }

    /// 起笔那头的小钩去掉，力度留重的。
    static func withoutHook(_ raw: [Knot], _ w: Double) -> [Knot] {
        let most = min(hook * w, mostHook)
        var skip = 0
        while raw.count - skip > 3 && skip < 2 {
            let a = raw[skip].at, b = raw[skip + 1].at, c = raw[skip + 2].at
            if length(b - a) >= most || straightness(a, b, c) > hookTurn { break }
            skip += 1
        }
        if skip == 0 { return raw }
        var out = Array(raw[skip...])
        out[0].radius = raw[0...skip].map(\.radius).max()!
        return out
    }

    static func sparsePath(
        _ given: [Knot], _ w: Double, _ dense: (start: Double, end: Double, step: Double)?, start: Bool, end: Bool
    ) -> [Knot] {
        var raw = given.indices.filter { $0 == 0 || length(given[$0].at - given[$0 - 1].at) > 1e-6 }.map { given[$0] }
        if start { raw = withoutHook(raw, w) }
        if end { raw = withoutHook(raw.reversed(), w).reversed() }
        let n = raw.count
        if n < 2 { return raw }
        let at = raw.indices.map { i -> Knot in
            let (p, total) = weight[min(2, min(i, n - 1 - i))]
            var r = raw[i].radius * p[0]
            for j in 1..<max(1, p.count) { r += (raw[i - j].radius + raw[i + j].radius) * p[j] }
            return Knot(at: raw[i].at, radius: r / total)
        }
        var left = 0.0, gone = 0.0, out = [at[0]], from = 0
        for i in 0..<(n - 1) { left += length(at[i + 1].at - at[i].at) }
        while from + 1 < n {
            var to = from + 1
            while to + 1 < n && straightness(at[to - 1].at, at[to].at, at[to + 1].at) > sparseCorner { to += 1 }
            let (place, bent, h) = relax(at[from...to].map(\.at))
            for i in 0..<(to - from) {
                let a = at[from + i], b = at[from + i + 1], d = length(b.at - a.at), k = h[i] * h[i] / 6
                let curl = 6 * k * (length(bent[i]) + length(bent[i + 1]))
                left -= d
                var gap = Double.infinity
                if let dense = dense, gone < dense.start || left < dense.end { gap = dense.step }
                gone += d
                var steps = 1
                while steps < sparseSteps
                    && (curl > bend * Double(steps * steps) || curl > veer * d * Double(steps) || d > gap * Double(steps))
                { steps += 1 }
                for j in 1...steps {
                    let t = Double(j) / Double(steps), u = 1 - t
                    let line = place[i] * u + place[i + 1] * t
                    let bow = bent[i] * (k * (u * u * u - u)) + bent[i + 1] * (k * (t * t * t - t))
                    out.append(Knot(at: line + bow, radius: u * a.radius + t * b.radius))
                }
            }
            from = to
        }
        return out
    }

    /// 平滑样条：挪好的点、每个点上的二阶导数、每一段的参数长度。
    static func relax(_ points: [Point]) -> (place: [Point], bend: [Point], h: [Double]) {
        let n = points.count, m = n - 2
        let d = zip(points, points.dropFirst()).map { length($1 - $0) }
        let h = d.map { $0.squareRoot() * $0.squareRoot().squareRoot() }
        var place = points, bend = [Point](repeating: Point(0, 0), count: n)
        if m < 1 { return (place, bend, h) }
        var loose = [0.0]
        for i in 1...m {
            let near = min(h[i - 1], h[i])
            loose.append(sparseLoose * near * near * near)
        }
        loose.append(0)
        func one(_ i: Int) -> Double { 1 / h[i] }
        func two(_ i: Int) -> Double { -1 / h[i] - 1 / h[i + 1] }
        func three(_ i: Int) -> Double { 1 / h[i + 1] }
        var first = [Double](), second = [Double](), diagonal = [Double](), z = [Point]()
        for i in 0..<m {
            let l2 = i > 1 ? three(i - 2) * one(i) * loose[i] / diagonal[i - 2] : 0
            var l1 = 0.0
            if i > 0 {
                var beside = h[i] / 6 + two(i - 1) * one(i) * loose[i]
                beside += three(i - 1) * two(i) * loose[i + 1]
                l1 = (beside - (i > 1 ? l2 * diagonal[i - 2] * first[i - 1] : 0)) / diagonal[i - 1]
            }
            var own = (h[i] + h[i + 1]) / 3
            own += one(i) * one(i) * loose[i]
            own += two(i) * two(i) * loose[i + 1]
            own += three(i) * three(i) * loose[i + 2]
            if i > 0 { own -= l1 * l1 * diagonal[i - 1] }
            if i > 1 { own -= l2 * l2 * diagonal[i - 2] }
            first.append(l1)
            second.append(l2)
            diagonal.append(own)
            var row = (points[i + 2] - points[i + 1]) / h[i + 1] - (points[i + 1] - points[i]) / h[i]
            if i > 0 { row -= z[i - 1] * l1 }
            if i > 1 { row -= z[i - 2] * l2 }
            z.append(row)
        }
        for i in stride(from: m - 1, through: 0, by: -1) {
            var v = z[i] / diagonal[i]
            if i + 1 < m { v -= bend[i + 2] * first[i + 1] }
            if i + 2 < m { v -= bend[i + 3] * second[i + 2] }
            bend[i + 1] = v
        }
        for i in 1...m {
            let move = ((bend[i + 1] - bend[i]) / h[i] - (bend[i] - bend[i - 1]) / h[i - 1]) * -loose[i]
            let far = length(move)
            place[i] += move * min(1, sparseNudge * min(d[i - 1], d[i]) / (far == 0 ? 1 : far))
        }
        return (place, bend, h)
    }
}
