import XCTest

@testable import CanvasCore

/// 笔迹轮廓对着共用的标准样例测：tests/fixtures/outlines/samples.json。红了改代码，不改样例。
final class OutlineTests: XCTestCase {
    struct Samples: Decodable {
        struct Style: Decodable { let alpha: Double }
        struct Case: Decodable {
            let name: String, tool: String, w: Double, cut: Int, p: [Double], outline: [[Double]]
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
        XCTAssertGreaterThan(samples.cases.count, 20)
        for one in samples.cases {
            let got = Outline.points(Self.points(one.p), tool: Tool(rawValue: one.tool)!, width: one.w, cut: one.cut)
            XCTAssertEqual(got.count, one.outline.count, one.name)
            for (i, (a, b)) in zip(got, one.outline).enumerated() where abs(a.x - b[0]) > samples.tolerance || abs(a.y - b[1]) > samples.tolerance {
                XCTFail("\(one.name)：第 \(i) 个点 \(a)，应该是 \(b)")
                break
            }
        }
    }

    func testTheOpacityIsTheAgreedOne() throws {
        let tools = try Self.samples().tools
        XCTAssertEqual(tools.count, Tool.allCases.count)
        for tool in Tool.allCases { XCTAssertEqual(tools[tool.rawValue]?.alpha, tool.alpha) }
    }

    /// 切成小块之后，每个地方绕了几圈和不切时一样。
    func testCuttingTheOutlineIntoBlocksChangesNothing() throws {
        for one in try Self.samples().cases {
            let outline = Outline.points(Self.points(one.p), tool: Tool(rawValue: one.tool)!, width: one.w, cut: one.cut)
            let shape = try XCTUnwrap(Shape(contours: [outline]), one.name)
            var whole = [outline[0]]
            for i in 1..<(outline.count - 1) { whole.append((outline[i] + outline[i + 1]) / 2) }
            for step in 0..<400 {
                let at = shape.box.min + Point(Double(step % 20) + 0.37, Double(step / 20) + 0.41) / 20
                    * Point(shape.box.width, shape.box.height)
                // 每段曲线拿弦代替，两边的比法相同
                let want = Self.winding(whole.indices.map { (whole[$0], whole[($0 + 1) % whole.count]) }, at)
                let got = Self.winding(shape.edges.map { edge in
                    XCTAssertLessThanOrEqual(max(edge.from.x, edge.to.x), edge.right)
                    return (Point(edge.from) + shape.box.min, Point(edge.to) + shape.box.min)
                }, at)
                XCTAssertEqual(got, want, "\(one.name) \(at)")
            }
        }
    }

    /// 边界只走一遍的那份，盖住的地方和标准轮廓一样。
    func testGoingAroundOnceCoversTheSamePlaces() throws {
        for one in try Self.samples().cases where one.cut == 0 {
            let points = Self.points(one.p), tool = Tool(rawValue: one.tool)!
            let whole = Outline.points(points, tool: tool, width: one.w)
            let once = Outline.contours(points, tool: tool, width: one.w)
            let box = Box.around(whole)!, before = Self.curve(whole), after = once.map(Self.curve)
            var random = SystemRandomNumberGenerator()
            var off = 0
            for _ in 0..<500 {
                let at = Point(.random(in: box.min.x...box.max.x, using: &random), .random(in: box.min.y...box.max.y, using: &random))
                let covered = after.contains { Outline.surrounds($0, at) }
                if Outline.surrounds(before, at) != covered { off += 1 }
            }
            // 圆弧取的点不同，边上差一线
            XCTAssertLessThan(off, 6, one.name)
        }
    }

    /// 画出来的曲线，每段取四个点。
    static func curve(_ p: [Point]) -> [Point] {
        var out = [p[0]]
        for i in 1..<(p.count - 1) {
            let from = out[out.count - 1], to = (p[i] + p[i + 1]) / 2
            for k in 1...4 {
                let t = Double(k) / 4
                let ab = from + (p[i] - from) * t, bc = p[i] + (to - p[i]) * t
                out.append(ab + (bc - ab) * t)
            }
        }
        return out
    }

    static func winding(_ lines: [(Point, Point)], _ at: Point) -> Int {
        lines.reduce(0) { sum, line in
            let (a, b) = line
            guard (a.y <= at.y) != (b.y <= at.y) else { return sum }
            let x = a.x + (b.x - a.x) * (at.y - a.y) / (b.y - a.y)
            return x < at.x ? sum + (a.y < b.y ? 1 : -1) : sum
        }
    }
}
