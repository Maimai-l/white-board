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
            let shape = try XCTUnwrap(Shape(outline: outline), one.name)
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

    static func winding(_ lines: [(Point, Point)], _ at: Point) -> Int {
        lines.reduce(0) { sum, line in
            let (a, b) = line
            guard (a.y <= at.y) != (b.y <= at.y) else { return sum }
            let x = a.x + (b.x - a.x) * (at.y - a.y) / (b.y - a.y)
            return x < at.x ? sum + (a.y < b.y ? 1 : -1) : sum
        }
    }
}
