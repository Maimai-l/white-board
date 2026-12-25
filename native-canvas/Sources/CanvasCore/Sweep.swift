import Foundation

/// 荧光笔：竖着拿的扁笔尖沿路径扫过的地方，往回折一次叠一层。stroke.js 的 strokeSweep 的移植。
///
/// 一段路径扫过的是一个凸多边形，一层是这些多边形的并集。显卡按边累加覆盖率，挨着的多边形互相压着，
/// 边上会算重，画出来就是锯齿。所以交给显卡的不是这些多边形，而是绕着并集走一圈的一条闭合折线（around）。
enum Sweep {
    static let thickness = 0.26
    static let corner = 0.07
    static let evenNib = 0.25

    /// 一层：路径上的点，和每一段两头各要不要按切口裁平。
    struct Run {
        var path: [Point]
        var clip: [Int]
    }

    struct Plan {
        var nib: [Point]
        var runs: [Run]
        /// 切口：过哪一点、留哪一边
        var cuts: [(at: Point, keep: Point)]
    }

    static func plan(_ stroke: [InkPoint], width: Double, cut: Int, tip: Int = 0, open: Bool = false) -> Plan? {
        guard !stroke.isEmpty else { return nil }
        let w = max(width, 0.6)
        let (one, even) = drawn(stroke)
        let nib = self.nib(w, even: even)
        let tolerance = w * (even ? 1.0 / 1000 : 1.0 / 250)
        let raw = Outline.samples(stroke) { _ in 0 }
        let walked: [Point]
        if Outline.isEven(stroke, tip) {
            walked = bend(Outline.evenPath(raw).map(\.at), tolerance)
        } else if Outline.isSparse(stroke, tip) {
            walked = Outline.sparsePath(raw, w, nil, start: cut & 1 == 0, end: cut & 2 == 0 && !open).map(\.at)
        } else {
            walked = Outline.inkPath(raw).map(\.at)
        }
        let pts = thin(walked, tolerance)
        if pts.count < 2 { return Plan(nib: nib, runs: [Run(path: pts, clip: [])], cuts: []) }
        var runs = (one ? [pts] : folds(pts, w * thickness)).map { Run(path: $0, clip: Array(repeating: 0, count: $0.count - 1)) }
        // 离切口超过一个笔宽的笔尖够不到切口，不用裁
        func reach(_ bit: Int, _ order: [(run: Int, segment: Int)]) {
            var gone = 0.0
            for (r, s) in order {
                if gone > w { return }
                runs[r].clip[s] |= bit
                let d = runs[r].path[s + 1] - runs[r].path[s]
                gone += hypot(d.x, d.y)
            }
        }
        let order = runs.indices.flatMap { r in runs[r].clip.indices.map { (run: r, segment: $0) } }
        if cut & 1 != 0 { reach(1, order) }
        if cut & 2 != 0 { reach(2, order.reversed()) }
        let last = pts[pts.count - 1]
        return Plan(nib: nib, runs: runs, cuts: [(pts[0], pts[1] - pts[0]), (last, pts[pts.count - 2] - last)])
    }

    /// 和 stroke.js 一样的几层凸多边形：标准样例和 CoreGraphics 的标准答案用它。
    static func layers(_ stroke: [InkPoint], width: Double, cut: Int = 0, tip: Int = 0, open: Bool = false) -> [[[Point]]] {
        guard let plan = plan(stroke, width: width, cut: cut, tip: tip, open: open) else { return [] }
        return plan.runs.map { run in
            if run.path.count == 1 { return [plan.nib.map { run.path[0] + $0 }] }
            return run.clip.indices.compactMap { i in
                let whole = sweep(plan.nib, run.path[i], run.path[i + 1])
                let poly = clipped(whole, run.clip[i], plan)
                return poly.count > 2 ? poly : nil
            }
        }
    }

    /// 每一层绕着边走一圈的闭合折线。裁过和没裁的几段分开，各走各的。
    static func contours(_ stroke: [InkPoint], width: Double, cut: Int = 0, tip: Int = 0, open: Bool = false) -> [[[Point]]] {
        guard let plan = plan(stroke, width: width, cut: cut, tip: tip, open: open) else { return [] }
        return plan.runs.map { run in
            if run.path.count == 1 { return [plan.nib.map { run.path[0] + $0 }] }
            var out = [[Point]](), start = 0
            for i in 1...run.clip.count where i == run.clip.count || run.clip[i] != run.clip[start] {
                out.append(clipped(around(Array(run.path[start...i]), plan.nib), run.clip[start], plan))
                start = i
            }
            return out.filter { $0.count > 2 }
        }
    }

    static func clipped(_ poly: [Point], _ bits: Int, _ plan: Plan) -> [Point] {
        var poly = poly
        for (bit, cut) in plan.cuts.enumerated() where bits & (1 << bit) != 0 { poly = half(poly, cut.at, cut.keep) }
        return poly
    }

    /// 路径走过去再走回来，笔尖在外侧转着跟：每个地方绕的圈数，是路径有几截经过「笔尖够得到这里」的范围，
    /// 所以盖住的地方都大于 0，边界只走一遍（多边形卷积）。
    static func around(_ path: [Point], _ nib: [Point]) -> [Point] {
        let n = nib.count
        var ways = [Point]()
        var stops = [Point]()
        for p in path where stops.last != p {
            if let last = stops.last { ways.append(p - last) }
            stops.append(p)
        }
        guard !ways.isEmpty else { return nib.map { path[0] + $0 } }
        // 往 way 走时，右手边最靠外的是笔尖的哪个角
        func corner(_ way: Point) -> Int {
            var best = 0, most = -Double.infinity
            for (i, p) in nib.enumerated() {
                let out = p.x * way.y - p.y * way.x
                if out > most { (best, most) = (i, out) }
            }
            return best
        }
        var out = [Point]()
        out.reserveCapacity(ways.count * 4 + n)
        var here = corner(ways[0])
        func turn(at p: Point, from a: Point, to b: Point, left: Bool) {
            let there = corner(b)
            out.append(p + nib[here])
            while here != there {
                here = (here + (left ? 1 : n - 1)) % n
                out.append(p + nib[here])
            }
        }
        func bends(_ i: Int) -> Bool { ways[i - 1].x * ways[i].y - ways[i - 1].y * ways[i].x >= 0 }
        for i in 1..<max(1, ways.count) { turn(at: stops[i], from: ways[i - 1], to: ways[i], left: bends(i)) }
        turn(at: stops[ways.count], from: ways[ways.count - 1], to: -ways[ways.count - 1], left: true)
        for i in (1..<max(1, ways.count)).reversed() { turn(at: stops[i], from: -ways[i], to: -ways[i - 1], left: !bends(i)) }
        turn(at: stops[0], from: -ways[0], to: ways[0], left: true)
        return out
    }

    /// 是不是形状识别画出来的一笔：one 只涂一层，even 用圆笔尖。
    static func drawn(_ p: [InkPoint]) -> (one: Bool, even: Bool) {
        var one = false, even = p.count > 3
        for i in 1..<max(1, p.count) {
            if p[i].pressure != p[0].pressure { return (false, false) }
            if i > 1 && !one { one = p[i].at == p[i - 1].at && p[i].at == p[i - 2].at }
            if even && i + 1 < p.count { even = p[i].at == p[i - 1].at || p[i].at == p[i + 1].at }
        }
        return (one || even, even)
    }

    static func nib(_ w: Double, even: Bool) -> [Point] {
        let root3 = 3.0.squareRoot() / 2, root2 = 2.0.squareRoot() / 2
        let c15 = (6.0.squareRoot() + 2.0.squareRoot()) / 4, s15 = (6.0.squareRoot() - 2.0.squareRoot()) / 4
        let quarter = even ? [Point(1, 0), Point(c15, s15), Point(root3, 0.5), Point(root2, root2), Point(0.5, root3), Point(s15, c15)]
            : [Point(1, 0), Point(root3, 0.5), Point(0.5, root3), Point(0, 1)]
        let r = w * (even ? evenNib : corner)
        let cx = even ? 0 : w * thickness / 2 - r, cy = even ? 0 : w / 2 - r
        return quarter.map { Point(cx + r * $0.x, cy + r * $0.y) } + quarter.map { Point(-cx - r * $0.y, cy + r * $0.x) }
            + quarter.map { Point(-cx - r * $0.x, -cy - r * $0.y) } + quarter.map { Point(cx + r * $0.y, -cy - r * $0.x) }
    }

    /// 笔尖从 a 挪到 b 扫过的凸多边形。
    static func sweep(_ nib: [Point], _ a: Point, _ b: Point) -> [Point] {
        let d = b - a, n = nib.count
        func ahead(_ i: Int) -> Bool {
            let e = nib[(i + 1) % n] - nib[i % n]
            return e.y * d.x - e.x * d.y > 0
        }
        var out = [Point](), before = ahead(n - 1)
        for i in 0..<n {
            let after = ahead(i)
            if before { out.append(b + nib[i]) }
            if !before || !after { out.append(a + nib[i]) }
            if !before && after { out.append(b + nib[i]) }
            before = after
        }
        return out
    }

    /// 只留 (p - at)·keep >= 0 的那一半。
    static func half(_ poly: [Point], _ at: Point, _ keep: Point) -> [Point] {
        func side(_ p: Point) -> Double { (p.x - at.x) * keep.x + (p.y - at.y) * keep.y }
        var out = [Point]()
        for i in poly.indices {
            let p = poly[i], q = poly[(i + 1) % poly.count]
            let sp = side(p), sq = side(q)
            if sp >= 0 { out.append(p) }
            if (sp >= 0) != (sq >= 0) { out.append(p + (q - p) * (sp / (sp - sq))) }
        }
        return out
    }

    /// 折线换成穿过相邻两点中点的曲线，再切成短直线。
    static func bend(_ pts: [Point], _ tolerance: Double) -> [Point] {
        if pts.count < 3 { return pts }
        var out = [pts[0]], from = pts[0]
        for i in 1..<(pts.count - 1) {
            let c = pts[i], to = (c + pts[i + 1]) / 2
            let e = from - c * 2 + to
            var steps = 1
            while steps < 32 && (e.x * e.x + e.y * e.y).squareRoot() > 4 * tolerance * Double(steps * steps) { steps += 1 }
            for k in 1...steps {
                let t = Double(k) / Double(steps), u = 1 - t
                out.append(from * (u * u) + c * (2 * u * t) + to * (t * t))
            }
            from = to
        }
        out.append(pts[pts.count - 1])
        return out
    }

    /// 按 Ramer–Douglas–Peucker 抽稀。
    static func thin(_ pts: [Point], _ tolerance: Double) -> [Point] {
        var keep = Array(repeating: false, count: pts.count)
        keep[0] = true
        keep[pts.count - 1] = true
        var stack = [(0, pts.count - 1)]
        while let (a, b) = stack.popLast() {
            let d = pts[b] - pts[a], span = d.x * d.x + d.y * d.y
            var best = tolerance * tolerance, far = -1
            for i in stride(from: a + 1, to: b, by: 1) {
                let p = pts[i] - pts[a]
                let t = span > 0 ? min(1, max(0, (p.x * d.x + p.y * d.y) / span)) : 0
                let e = p - d * t
                let off = e.x * e.x + e.y * e.y
                if off > best * (1 + 1e-6) { (best, far) = (off, i) }
            }
            if far < 0 { continue }
            keep[far] = true
            stack += [(a, far), (far, b)]
        }
        return pts.indices.filter { keep[$0] }.map { pts[$0] }
    }

    /// 路径在哪里往回折，切成几段。先按左右切；左右没走出笔尖的厚度就按上下切。
    static func folds(_ pts: [Point], _ slack: Double) -> [[Point]] {
        let xs = pts.map(\.x)
        let values = xs.max()! - xs.min()! > slack ? xs : pts.map(\.y)
        var runs = [[Point]](), start = 0, far = 0, heading = 0.0
        for i in 1..<pts.count {
            let moved = values[i] - values[far]
            if heading == 0 {
                let off = values[i] - values[start]
                if abs(off) > slack {
                    heading = off > 0 ? 1 : -1
                    far = i
                }
            } else if moved * heading >= 0 {
                far = i
            } else if -moved * heading > slack {
                runs.append(Array(pts[start...far]))
                start = far
                heading = -heading
                far = i
            }
        }
        runs.append(Array(pts[start...]))
        return runs
    }
}
