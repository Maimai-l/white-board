import XCTest

@testable import CanvasCore

/// 笔迹轮廓对着共用的标准样例测：tests/fixtures/outlines/samples.json。红了改代码，不改样例。
final class OutlineTests: XCTestCase {
    struct Samples: Decodable {
        struct Style: Decodable { let alpha: Double }
        struct Case: Decodable {
            let name: String, tool: String, w: Double, cut: Int, p: [Double]
            let outline: [[Double]]?, sweep: [[[[Double]]]]?

            var stroke: Stroke {
                var made = Stroke(points: OutlineTests.points(p), tool: Tool(rawValue: tool)!, color: 0xfed031, width: w)
                made.cut = cut
                return made
            }
        }
        let tolerance: Double
        let tools: [String: Style]
        let cases: [Case]
    }

    static func samples() throws -> Samples {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../tests/fixtures/outlines/samples.json")
        return try JSONDecoder().decode(Samples.self, from: Data(contentsOf: file))
    }

    static func points(_ flat: [Double]) -> [InkPoint] {
        stride(from: 0, to: flat.count, by: 3).map { InkPoint(flat[$0], flat[$0 + 1], flat[$0 + 2]) }
    }

    func testTheOutlinesAreTheAgreedOnes() throws {
        let samples = try Self.samples()
        XCTAssertGreaterThan(samples.cases.count, 40)
        for one in samples.cases {
            let got = one.stroke.outlines(), want = one.sweep ?? [[one.outline!]]
            XCTAssertEqual(got.map { $0.map(\.count) }, want.map { $0.map(\.count) }, one.name)
            for (i, (a, b)) in zip(got.joined().joined(), want.joined().joined()).enumerated()
            where abs(a.x - b[0]) > samples.tolerance || abs(a.y - b[1]) > samples.tolerance {
                XCTFail("\(one.name)：第 \(i) 个点 \(a)，应该是 \(b)")
                break
            }
        }
    }

    func testTheOpacityIsTheAgreedOne() throws {
        let tools = try Self.samples().tools
        XCTAssertEqual(tools.count, Tool.allCases.count)
        for tool in Tool.allCases { XCTAssertEqual(tools[tool.rawValue]?.alpha, tool.alpha) }
        // 浅颜色 0.8，黑色 0.3，中间的跟着深浅走
        XCTAssertEqual([0xfed031, 0x000000, 0x4040ff].map { Tool.highlighter.alpha($0) }, [0.8, 0.3, 0.61], "和 stroke.js 的 inkAlpha 算的一样")
        XCTAssertEqual(Tool.marker.alpha(0), 1)
    }

    /// 交给显卡的边：每一层绕着每个地方走的圈数，盖住的大于 0，没盖住的是 0。钢笔的圈数和轮廓一样多。
    func testTheEdgesGoAroundTheSamePlaces() throws {
        for one in try Self.samples().cases {
            let shape = try XCTUnwrap(one.stroke.shape(), one.name)
            // 钢笔的比「只走一遍」的那条；它和标准轮廓盖住的地方一不一样，由 RenderTests 对着画出来的图查
            let layers = one.sweep != nil ? one.stroke.outlines()
                : [[Outline.points(one.stroke.points, tool: one.stroke.tool, width: one.w, cut: one.cut, once: true)]]
            XCTAssertEqual(shape.layers.count, layers.count, one.name)
            for edge in shape.edges { XCTAssertLessThanOrEqual(max(edge.from.x, edge.to.x), edge.right) }
            for (range, layer) in zip(shape.layers, layers) {
                let lines = shape.edges[range].map { (Point($0.from) + shape.box.min, Point($0.to) + shape.box.min) }
                let wanted = layer.map { Self.sides(one.sweep != nil ? $0 : Self.chords($0)) }
                for step in 0..<900 {
                    let at = shape.box.min + Point(Double(step % 30) + 0.37, Double(step / 30) + 0.41) / 30
                        * Point(shape.box.width, shape.box.height)
                    let got = Self.winding(lines, at)
                    if one.sweep == nil {
                        // 每段曲线拿弦代替，两边的比法相同
                        XCTAssertEqual(got, Self.winding(wanted[0], at), "\(one.name) \(at)")
                    } else {
                        let covered = wanted.contains { Self.winding($0, at) != 0 }
                        XCTAssertEqual(abs(got) > 0, covered, "\(one.name) \(at) 绕了 \(got) 圈")
                    }
                }
            }
        }
    }

    /// 荧光笔的边只走一遍：一笔直线，边上一小段里没有第二条边。走两遍的话那里的抗锯齿会算重，变成锯齿。
    func testAHighlighterLineHasEachSideOnce() throws {
        let line = Stroke(points: (0..<60).map { InkPoint(Double($0) * 3, Double($0) * 0.6, 0.5) }, tool: .highlighter, color: 0xfed031, width: 18)
        let shape = try XCTUnwrap(line.shape())
        XCTAssertEqual(shape.layers.count, 1)
        // 竖着切一刀：只碰到上下两条边，不是每个凸多边形两条
        let across = shape.edges.filter { ($0.from.x <= 90) != ($0.to.x <= 90) }
        XCTAssertEqual(across.count, 2)
    }

    /// 每段曲线的两头。
    static func chords(_ p: [Point]) -> [Point] {
        var out = [p[0]]
        for i in 1..<(p.count - 1) { out.append((p[i] + p[i + 1]) / 2) }
        return out
    }

    static func sides(_ p: [Point]) -> [(Point, Point)] { p.indices.map { (p[$0], p[($0 + 1) % p.count]) } }

    static func winding(_ lines: [(Point, Point)], _ at: Point) -> Int {
        lines.reduce(0) { sum, line in
            let (a, b) = line
            guard (a.y <= at.y) != (b.y <= at.y) else { return sum }
            let x = a.x + (b.x - a.x) * (at.y - a.y) / (b.y - a.y)
            return x < at.x ? sum + (a.y < b.y ? 1 : -1) : sum
        }
    }
}
