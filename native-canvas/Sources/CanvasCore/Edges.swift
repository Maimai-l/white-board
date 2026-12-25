import Foundation

/// 世界坐标里的矩形。
public struct Box: Equatable {
    public var min: Point
    public var max: Point

    public init(min: Point, max: Point) {
        self.min = min
        self.max = max
    }

    public init(_ x: Double, _ y: Double, _ width: Double, _ height: Double) {
        self.init(min: Point(x, y), max: Point(x + width, y + height))
    }

    public var width: Double { max.x - min.x }
    public var height: Double { max.y - min.y }

    public func meets(_ other: Box) -> Bool {
        min.x < other.max.x && other.min.x < max.x && min.y < other.max.y && other.min.y < max.y
    }

    public func contains(_ p: Point) -> Bool { p.x >= min.x && p.x <= max.x && p.y >= min.y && p.y <= max.y }
    public func joined(_ other: Box) -> Box { Box(min: pointwiseMin(min, other.min), max: pointwiseMax(max, other.max)) }
    public func grown(_ by: Double) -> Box { Box(min: min - by, max: max + by) }

    public static func around(_ points: [Point]) -> Box? {
        guard let first = points.first else { return nil }
        var box = Box(min: first, max: first)
        for p in points {
            box.min = pointwiseMin(box.min, p)
            box.max = pointwiseMax(box.max, p)
        }
        return box
    }
}

/// 交给显卡的一段边：二次贝塞尔，坐标相对于这一笔的左上角。内存布局和 Shaders.swift 里的 Edge 一样。
public struct Edge: Equatable {
    public var from: SIMD2<Float>
    public var control: SIMD2<Float>
    public var to: SIMD2<Float>
    /// 这一段所在的小块最右到哪里
    public var right: Float
    /// 1 是直线：不用再分段
    public var straight: Float
}

/// 一笔算好的几何。
public struct Shape {
    public var edges: [Edge]
    /// 每一层是 edges 里的哪一截。钢笔和马克笔只有一层，荧光笔往回折几次就多几层
    public var layers: [Range<Int>]
    /// 墨迹的包围盒，世界坐标；edges 相对于它的 min
    public var box: Box
    /// 弯得最厉害的一段离弦多远，世界单位：放得越大要分得越细
    public var bend: Double

    /// 一层是几条闭合路径。straight 是折线；不是的话，点是二次贝塞尔的控制点，曲线穿过相邻两点的中点，
    /// 和 stroke.js 的 quadPath 一样。
    ///
    /// 显卡按「每条边右边的面积」累加覆盖率，一条边要画到它所在的闭合路径的最右边。整笔算一条路径的话，
    /// 画满屏的一笔每条边都要画到屏幕那头。所以沿着笔迹每隔一段横着切一刀，切成一个个小的闭合块：
    /// 切口在相邻两块里方向相反，加起来正好抵消，结果和不切完全一样。
    public init?(layers paths: [[[Point]]], straight: Bool) {
        let paths = paths.map { $0.filter { $0.count >= (straight ? 3 : 4) } }.filter { !$0.isEmpty }
        guard let box = Box.around(paths.flatMap { $0.flatMap { $0 } }) else { return nil }
        self.box = box
        bend = 0
        edges = []
        layers = []
        for contours in paths {
            let start = edges.count
            for contour in contours { add(contour, straight) }
            layers.append(start..<edges.count)
        }
    }

    private mutating func add(_ p: [Point], _ straight: Bool) {
        let curves = straight ? p.count - 1 : p.count - 2
        edges.reserveCapacity(edges.count + curves + curves / 5 + 4)
        let origin = box.min
        func near(_ q: Point) -> SIMD2<Float> { SIMD2<Float>(q - origin) }
        // node(i) 是第 i 段的终点，node(0) 是起点
        func node(_ i: Int) -> Point { i == 0 || straight ? p[i] : (p[i] + p[i + 1]) / 2 }

        var a = 0, b = curves
        while a < b {
            var nextA = b, nextB = b
            if b - a > Shape.block * 3 {
                nextA = a + Shape.block
                // 对面那一侧：从 b 往回找离 nextA 最近的点
                let from = node(nextA)
                var best = Double.infinity
                for i in Swift.max(nextA, b - Shape.block * 4)...(b - 1) {
                    let d = node(i) - from
                    let distance = d.x * d.x + d.y * d.y
                    if distance < best { (best, nextB) = (distance, i) }
                }
            }
            let start = edges.count
            var right = -Float.infinity
            func add(curve i: Int) {
                if straight { return add(lineFrom: node(i - 1), to: node(i)) }
                let from = node(i - 1), control = p[i], to = node(i)
                let off = from - control * 2 + to
                bend = Swift.max(bend, hypot(off.x, off.y) / 4)
                let edge = Edge(from: near(from), control: near(control), to: near(to), right: 0, straight: 0)
                right = Swift.max(right, edge.from.x, edge.control.x, edge.to.x)
                edges.append(edge)
            }
            func add(lineFrom from: Point, to: Point) {
                let edge = Edge(from: near(from), control: near((from + to) / 2), to: near(to), right: 0, straight: 1)
                right = Swift.max(right, edge.from.x, edge.to.x)
                edges.append(edge)
            }
            if a < nextA { for i in (a + 1)...nextA { add(curve: i) } }
            if nextA < nextB {
                add(lineFrom: node(nextA), to: node(nextB))
            }
            if nextB < b { for i in (nextB + 1)...b { add(curve: i) } }
            add(lineFrom: node(b), to: node(a))
            for i in start..<edges.count { edges[i].right = right }
            (a, b) = nextA < nextB ? (nextA, nextB) : (b, b)
        }
    }

    static let block = 12

    /// 放大 scale 倍（世界单位到像素）时一段曲线分成几段，离真正的曲线不到 0.05 像素。
    public func segments(scale: Double) -> Int {
        Swift.min(16, Swift.max(1, Int((bend * scale / 0.05).squareRoot().rounded(.up))))
    }
}

/// 画好等着上屏的一笔。
public struct Stroke {
    public var points: [InkPoint]
    public var tool: Tool
    /// 0xRRGGBB
    public var color: UInt32
    public var width: Double
    /// 橡皮切出来的平口：第 0 位是起笔，第 1 位是收笔
    public var cut = 0
    /// 怎么画，见 Outline.tip；0 是没有记（以前写的）
    public var tip = 0
    /// 还在写，末尾先不收尖
    public var open = false

    public init(points: [InkPoint], tool: Tool, color: UInt32, width: Double) {
        self.points = points
        self.tool = tool
        self.color = color
        self.width = width
    }

    public var alpha: Double { tool.alpha(color) }

    public func shape() -> Shape? {
        if tool == .highlighter { return Shape(layers: Sweep.contours(points, width: width, cut: cut, tip: tip, open: open), straight: true) }
        return Shape(layers: [[Outline.points(points, tool: tool, width: width, cut: cut, tip: tip, open: open)]], straight: false)
    }

    /// 墨迹的标准形状，每一层是几个闭合图形，按 nonzero 填。荧光笔的图形是折线，其余是 Shape 说的曲线。
    public func outlines() -> [[[Point]]] {
        if tool == .highlighter { return Sweep.layers(points, width: width, cut: cut, tip: tip, open: open) }
        return [[Outline.points(points, tool: tool, width: width, cut: cut, tip: tip, open: open)]]
    }
}
