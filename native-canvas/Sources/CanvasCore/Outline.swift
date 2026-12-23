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
    public var alpha: Double { self == .highlighter ? 0.3 : 1 }
    public var widthScale: Double { self == .pen ? 1 : self == .marker ? 2.6 : 6 }
}

/// 从采样点到轮廓：stroke.js 和 perfect-freehand 1.2.3 的移植，写法照 whiteboard/freehand.py。
///
/// 标准是 tests/fixtures/outlines/samples.json，每个坐标最多差 1e-6。常数、循环里浮点累加的次数、
/// 跳过的条件都不能改写，改了点数就不一样。
public enum Outline {
    static let inkScale = 10.0
    static let startNoise = 1.0
    static let endNoise = 3.0
    static let smoothing = 0.5
    static let follow = 0.15 + (1 - 0.5) * 0.85
    static let pi = Double.pi + 0.0001

    static let knee = 0.05
    static let floor = 0.2
    static let gamma = 1.2

    /// 单点半径：钢笔跟随压感，马克笔和荧光笔等宽。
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

    /// 轮廓点列。cut 的第 0、1 位：起笔、收笔是平口。
    public static func points(_ stroke: [InkPoint], tool: Tool, width: Double, cut: Int = 0) -> [Point] {
        let unit = max(width, 1e-6)
        var input = [InkPoint]()
        input.reserveCapacity(stroke.count + 4)
        for p in stroke {
            input.append(InkPoint(p.at.x * inkScale, p.at.y * inkScale, radius(tool, width, p.pressure) / unit))
        }
        let spine = Self.spine(input, startNoise: startNoise * inkScale)
        var out = outline(spine, size: max(width, 0.6) * inkScale, capStart: cut & 1 == 0, capEnd: cut & 2 == 0)
        for i in out.indices { out[i] /= inkScale }
        return out
    }

    struct SpinePoint {
        var at: Point
        var pressure: Double
        var vector: Point
        var running: Double
    }

    static func spine(_ input: [InkPoint], startNoise: Double) -> [SpinePoint] {
        guard let head = input.first else { return [] }
        var pts = input
        if pts.count == 2 {
            // 原版补的四个点不带压感，按没有压感算（0.5）
            let a = head.at, b = pts[1].at
            pts.removeLast()
            for i in 1..<5 {
                let p = a + (b - a) * (Double(i) / 4)
                pts.append(InkPoint(p.x, p.y, -1))
            }
        }
        if pts.count == 1 { pts.append(InkPoint(head.at.x + 1, head.at.y + 1, head.pressure)) }

        var out = [SpinePoint(at: head.at, pressure: head.pressure >= 0 ? head.pressure : 0.25, vector: Point(1, 1), running: 0)]
        out.reserveCapacity(pts.count)
        var reached = false
        var running = 0.0
        var prev = head.at
        let top = pts.count - 1
        for i in 1...top {
            let at = i == top ? pts[i].at : prev + (pts[i].at - prev) * follow
            if at == prev { continue }
            let step = at - prev
            running += hypot(step.y, step.x)
            if i < top && !reached {
                if running < startNoise { continue }
                reached = true
            }
            let back = prev - at
            out.append(SpinePoint(at: at, pressure: pts[i].pressure >= 0 ? pts[i].pressure : 0.5,
                                  vector: back / hypot(back.x, back.y), running: running))
            prev = at
        }
        out[0].vector = out.count > 1 ? out[1].vector : Point(0, 0)
        return out
    }

    static func turn(_ a: Point, around c: Point, by r: Double) -> Point {
        let s = sin(r), k = cos(r)
        let p = a - c
        return Point(p.x * k - p.y * s + c.x, p.x * s + p.y * k + c.y)
    }

    static func across(_ a: Point) -> Point { Point(a.y, -a.x) }
    static func dot(_ a: Point, _ b: Point) -> Double { a.x * b.x + a.y * b.y }

    static func outline(_ pts: [SpinePoint], size: Double, capStart: Bool, capEnd: Bool) -> [Point] {
        guard let first = pts.first, let last = pts.last, size > 0 else { return [] }
        let gap = (size * smoothing) * (size * smoothing)
        var left = [Point](), right = [Point]()
        left.reserveCapacity(pts.count * 2 + 64)
        right.reserveCapacity(pts.count)
        // 粗细全由 pressure 决定：thinning 取 1，半径就是 size * pressure
        var radius = size * (0.5 - (0.5 - last.pressure))
        var firstRadius: Double?
        var prevVector = first.vector
        var prevLeft = first.at, prevRight = first.at
        var sharpBefore = false

        for (i, p) in pts.enumerated() {
            let isLast = i == pts.count - 1
            if !isLast && last.running - p.running < endNoise { continue }
            radius = size * (0.5 - (0.5 - p.pressure))
            if firstRadius == nil { firstRadius = radius }
            radius = max(0.01, radius)
            let next = isLast ? p.vector : pts[i + 1].vector
            let ahead = isLast ? 1 : dot(p.vector, next)
            let sharp = dot(p.vector, prevVector) < 0 && !sharpBefore
            let sharpNext = ahead < 0

            if sharp || sharpNext {
                let offset = across(prevVector) * radius
                var a = prevLeft, b = prevRight
                var t = 0.0
                while t <= 1 {
                    a = turn(p.at - offset, around: p.at, by: pi * t)
                    left.append(a)
                    b = turn(p.at + offset, around: p.at, by: pi * -t)
                    right.append(b)
                    t += 1.0 / 13
                }
                prevLeft = a
                prevRight = b
                if sharpNext { sharpBefore = true }
                continue
            }
            sharpBefore = false
            if isLast {
                let offset = across(p.vector) * radius
                left.append(p.at - offset)
                right.append(p.at + offset)
                continue
            }
            let offset = across(next + (p.vector - next) * ahead) * radius
            let a = p.at - offset
            if i <= 1 || dot(prevLeft - a, prevLeft - a) > gap {
                left.append(a)
                prevLeft = a
            }
            let b = p.at + offset
            if i <= 1 || dot(prevRight - b, prevRight - b) > gap {
                right.append(b)
                prevRight = b
            }
            prevVector = p.vector
        }

        if pts.count == 1 {
            // 所有采样都在同一处：画一个圆点
            let start = first.at + across(Point(-1, -1)) / hypot(1, 1) * -(firstRadius ?? radius)
            var dotPoints = [Point](), t = 1.0 / 13
            while t <= 1 {
                dotPoints.append(turn(start, around: first.at, by: pi * 2 * t))
                t += 1.0 / 13
            }
            return dotPoints
        }

        if capEnd {
            let start = last.at + across(-last.vector) * radius
            var t = 1.0 / 29
            while t < 1 {
                left.append(turn(start, around: last.at, by: pi * 3 * t))
                t += 1.0 / 29
            }
        } else {
            let side = across(-last.vector) * radius
            left += [last.at + side, last.at + side * 0.99, last.at - side * 0.99, last.at - side]
        }
        // 起笔的帽子要用两侧的第一个点，先记下来
        let firstLeft = left[0], firstRight = right[0]
        left += right.reversed()
        if capStart {
            var t = 1.0 / 13
            while t <= 1 {
                left.append(turn(firstRight, around: first.at, by: pi * t))
                t += 1.0 / 13
            }
        } else {
            let corners = firstLeft - firstRight
            left += [first.at - corners * 0.5, first.at - corners * 0.51, first.at + corners * 0.51, first.at + corners * 0.5]
        }
        return left
    }
}
