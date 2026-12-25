import Foundation

public typealias Point = SIMD2<Double>

/// 笔迹上的一个点：世界坐标和压感。
public struct InkPoint: Equatable {
    public var at: Point
    public var pressure: Double

    public init(_ x: Double, _ y: Double, _ pressure: Double) {
        at = Point(x, y)
        self.pressure = pressure
    }
}

public enum Tool: String, CaseIterable {
    case pen, marker, highlighter

    /// 和 stroke.js 的 TOOLS 一样：不透明度，和线宽放大几倍。
    public var alpha: Double { self == .highlighter ? 0.8 : 1 }
    public var widthScale: Double { self == .pen ? 1 : self == .marker ? 2.6 : 6 }

    /// 荧光笔的颜色越深涂得越淡，黑色降到 0.3：深颜色涂在字上，字和涂的颜色就分不开了（stroke.js 的 inkAlpha）。
    public func alpha(_ color: UInt32) -> Double {
        guard self == .highlighter else { return alpha }
        func channel(_ shift: UInt32) -> Double { Double(color >> shift & 255) }
        let luma = (0.299 * channel(16) + 0.587 * channel(8) + 0.114 * channel(0)) / 255
        let light = min(1, max(0, (luma - 0.15) / 0.3))
        return ((0.3 + (alpha - 0.3) * light) * 100 + 0.5).rounded(.down) / 100
    }
}

/// 从采样点到墨迹的形状：stroke.js 的移植。钢笔和马克笔是一条轮廓（points），荧光笔的扁笔尖在 Sweep.swift。
///
/// 标准是 tests/fixtures/outlines/samples.json，每个坐标最多差 1e-6。为什么这样算，写在 stroke.js 里。
public enum Outline {
    static let startNoise = 1.0
    static let maxNudge = 0.5
    static let minSpacing = 0.2
    static let turnStep = Double.pi / 12

    static let knee = 0.05
    static let floor = 0.2
    static let gamma = 1.2

    /// 单点半径：钢笔跟随压感，马克笔等宽。
    public static func radius(_ tool: Tool, _ width: Double, _ pressure: Double) -> Double {
        let half = max(0.3, width / 2)
        guard tool == .pen else { return half }
        let p = min(1, max(0, pressure))
        let force = (p * (1 + knee)) / (p + knee)
        return half * (floor + (1 - floor) * pow(force, gamma))
    }

    /// 反解：想让笔迹粗到设定线宽的 factor 倍，压感该存什么值。
    public static func pressure(forFactor factor: Double) -> Double {
        let f = min(1, max(floor, factor))
        let force = pow((f - floor) / (1 - floor), 1 / gamma)
        return min(1, max(0, (force * knee) / (1 + knee - force)))
    }

    /// 路径上的一点和那里的笔尖半径。
    struct Knot {
        var at: Point
        var radius: Double
    }

    /// 笔走过的路径：起笔的抖动去掉，每个点和前后两个点按 1:2:1 平均，最多挪 maxNudge。
    static func path(_ stroke: [InkPoint], radius: (Double) -> Double) -> [Knot] {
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
        return raw.indices.map { i in
            guard i > 0, i + 1 < raw.count else { return raw[i] }
            let a = raw[i - 1], b = raw[i], c = raw[i + 1]
            let d = (a.at - b.at * 2 + c.at) / 4
            let length = (d.x * d.x + d.y * d.y).squareRoot()
            let k = min(1, maxNudge / (length == 0 ? 1 : length))
            return Knot(at: b.at + d * k, radius: (a.radius + 2 * b.radius + c.radius) / 4)
        }
    }

    /// 轮廓点列。cut 的第 0、1 位：起笔、收笔是平口。
    public static func points(_ stroke: [InkPoint], tool: Tool, width: Double, cut: Int = 0) -> [Point] {
        guard !stroke.isEmpty else { return [] }
        let near = min(max(width, 0.6) / 10, minSpacing)
        let smooth = path(stroke) { radius(tool, width, $0) }
        var kept = [Knot]()
        kept.reserveCapacity(smooth.count)
        next: for (i, knot) in smooth.enumerated() {
            while let last = kept.last {
                let off = knot.at - last.at
                let d = (off.x * off.x + off.y * off.y).squareRoot()
                if d <= last.radius - knot.radius { continue next }
                if d > knot.radius - last.radius {
                    if d < near && i + 1 < smooth.count { continue next }
                    if d >= near || kept.count == 1 { break }
                }
                kept.removeLast()
            }
            kept.append(knot)
        }
        return round(kept, cut)
    }

    /// 从 knot 往 normal 方向撑开，再转过 sweep 弧度，一路上的点（含两头）。
    static func arc(_ out: inout [Point], _ knot: Knot, _ normal: Point, _ sweep: Double) {
        let steps = max(1, Int((abs(sweep) / turnStep - 1e-9).rounded(.up)))
        for k in 0...steps {
            let c = cos(sweep * Double(k) / Double(steps)), s = sin(sweep * Double(k) / Double(steps))
            let to = Point(normal.x * c - normal.y * s, normal.x * s + normal.y * c)
            out.append(knot.at + to * knot.radius)
        }
    }

    /// 圆笔尖沿 path 扫过的轮廓。
    static func round(_ path: [Knot], _ cut: Int) -> [Point] {
        let n = path.count
        var left = [Point]()
        if n == 1 {
            arc(&left, path[0], Point(1, 0), .pi * 2)
            return left
        }
        var length = [Double](), side = [Point]() // 每一段往左撑开的方向
        for i in 0..<(n - 1) {
            let d = path[i + 1].at - path[i].at
            length.append((d.x * d.x + d.y * d.y).squareRoot())
            side.append(Point(-d.y / length[i], d.x / length[i]))
        }
        let turnCos = cos(turnStep)
        var mean = [side[0]], split = [false]
        for i in 1..<max(1, n - 1) {
            let a = side[i - 1], b = side[i], sum = a + b
            split.append(a.x * b.x + a.y * b.y < turnCos)
            let m = (sum.x * sum.x + sum.y * sum.y).squareRoot()
            mean.append(sum / (m == 0 ? 1 : m))
        }
        mean.append(side[n - 2])
        split.append(false)
        // 撑出去的点往回走的那几段，两头都改成各撑各的
        var again = true
        while again {
            again = false
            for i in 0..<(n - 1) {
                func along(_ at: Int) -> Double {
                    split[at] ? 0 : (mean[at].x * side[i].y - mean[at].y * side[i].x) * path[at].radius
                }
                let slip = along(i + 1) - along(i)
                if length[i] - abs(slip) > 1e-9 { continue }
                for at in [i, i + 1] where at != 0 && at != n - 1 && !split[at] {
                    split[at] = true
                    again = true
                }
            }
        }

        var right = [Point]()
        for i in 0..<n {
            let at = path[i].at, r = path[i].radius
            guard split[i] else {
                left.append(at + mean[i] * r)
                right.append(at - mean[i] * r)
                continue
            }
            let a = side[i - 1], b = side[i]
            let turn = atan2(a.x * b.y - a.y * b.x, a.x * b.x + a.y * b.y)
            let sign: Double = turn > 0 ? 1 : -1
            let inner = [at + a * r * sign, at, at, at + b * r * sign]
            if turn > 0 {
                left += inner
                arc(&right, path[i], -a, turn)
            } else {
                right += inner
                arc(&left, path[i], a, turn)
            }
        }

        func cap(_ knot: Knot, _ flat: Bool, _ from: Point) {
            if !flat { return arc(&left, knot, from, -.pi) }
            let corner = from * knot.radius
            left += [knot.at + corner, knot.at + corner, knot.at - corner, knot.at - corner]
        }
        cap(path[n - 1], cut & 2 != 0, side[n - 2])
        left += right.reversed()
        cap(path[0], cut & 1 != 0, -side[0])
        return left
    }
}
