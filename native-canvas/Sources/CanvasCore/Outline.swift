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

/// 从采样点到墨迹的形状：stroke.js 的移植。钢笔和马克笔是一条轮廓（points），
/// 由 perfect-freehand 算出来（Freehand.swift）；荧光笔的扁笔尖在 Sweep.swift。
///
/// 标准是 tests/fixtures/outlines/samples.json，每个坐标最多差 1e-6。为什么这样算，写在 stroke.js 里。
public enum Outline {
    static let startNoise = 1.0
    static let maxNudge = 0.5
    static let smoothing = 0.15
    static let streamline = 0.5
    /// 库里有几个写死的长度，按这么多倍放大了算，算完再缩回来
    static let inkScale = 10.0
    static let drawnCorner = 0.7

    static let knee = 0.05
    static let floor = 0.2
    static let gamma = 1.2
    /// 按下去之后墨不马上变细，见 stroke.js 的 WIDTH_HOLD、LIFTED、LIFT_REACH
    static let widthHold = 40.0
    static let lifted = 0.75
    static let liftReach = 0.5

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

    /// 荧光笔走过的路径：起笔的抖动去掉，每个点和前后两个点按 1:2:1 平均，最多挪 maxNudge。
    static func path(_ stroke: [InkPoint]) -> [Point] {
        var raw = [Point]()
        raw.reserveCapacity(stroke.count)
        for (i, p) in stroke.enumerated() {
            if raw.count == 1 && i + 1 < stroke.count {
                let d = p.at - raw[0]
                if d.x * d.x + d.y * d.y < startNoise * startNoise { continue }
            }
            raw.append(p.at)
        }
        return raw.indices.map { i in
            guard i > 0, i + 1 < raw.count else { return raw[i] }
            let d = (raw[i - 1] - raw[i] * 2 + raw[i + 1]) / 4
            let length = (d.x * d.x + d.y * d.y).squareRoot()
            return raw[i] + d * min(1, maxNudge / (length == 0 ? 1 : length))
        }
    }

    /// 每个采样点实际画多粗，和 stroke.js 的 heldRadii 相同：变粗马上跟，变细要走出一段才跟。
    static func heldRadii(_ stroke: [InkPoint], tool: Tool, width: Double) -> [Double] {
        var out = [Double](), held = 0.0
        out.reserveCapacity(stroke.count)
        for (i, p) in stroke.enumerated() {
            let raw = radius(tool, width, p.pressure)
            if raw < held {
                let d = p.at - stroke[i - 1].at
                held = raw + (held - raw) * exp(-(d.x * d.x + d.y * d.y).squareRoot() / widthHold)
            } else {
                held = raw
            }
            out.append(held)
        }
        return out
    }

    /// 去掉末尾抬笔时的小勾之后还剩几个点，和 stroke.js 的 pressedCount 相同。
    static func pressedCount(_ stroke: [InkPoint], tool: Tool, width: Double, radii: [Double]) -> Int {
        var count = stroke.count
        while count > 2 && radius(tool, width, stroke[count - 1].pressure) < radii[count - 1] * lifted { count -= 1 }
        let reach = radii[count - 1] * liftReach
        for p in stroke[count...] {
            let d = p.at - stroke[count - 1].at
            if d.x * d.x + d.y * d.y > reach * reach { return stroke.count }
        }
        return count
    }

    /// 轮廓点列。cut 的第 0、1 位：起笔、收笔是平口。
    /// once 是给显卡的那一种，见 Freehand.outline。
    public static func points(_ stroke: [InkPoint], tool: Tool, width: Double, cut: Int = 0, once: Bool = false) -> [Point] {
        guard !stroke.isEmpty else { return [] }
        let size = max(width, 0.6), drawn = Sweep.drawn(stroke).one
        var input = [InkPoint]()
        input.reserveCapacity(stroke.count)
        let radii = heldRadii(stroke, tool: tool, width: width)
        let count = cut & 2 != 0 ? stroke.count : pressedCount(stroke, tool: tool, width: width, radii: radii)
        for (i, p) in stroke.prefix(count).enumerated() {
            // 图形的转角是几个一样的点，库里两点间的方向要有长度，只留一个
            if drawn && i > 0 && p.at == stroke[i - 1].at { continue }
            input.append(InkPoint(p.at.x * inkScale, p.at.y * inkScale, radii[i] / size))
        }
        let path = Freehand.path(input, noise: startNoise * inkScale, streamline: drawn ? 0 : streamline)
        return Freehand.outline(path, size: size * inkScale, smoothing: smoothing, corner: drawn ? drawnCorner : 0, cut: cut, once: once)
            .map { $0 / inkScale }
    }
}
