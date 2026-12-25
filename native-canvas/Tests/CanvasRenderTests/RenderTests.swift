import CanvasCore
import CanvasReference
import CoreGraphics
import Foundation
import XCTest

@testable import CanvasRender

/// 画出来的图对不对。标准是同样的路径用 CoreGraphics 在处理器上画的。
final class RenderTests: XCTestCase {
    let size = Point(420, 300)

    override class func setUp() {
        #if os(macOS)
        _ = CGMainDisplayID() // 没有它，命令行里跑的测试拿不到显卡
        #endif
    }

    func canvas(_ strokes: [Stroke] = []) throws -> Canvas {
        let canvas = Canvas(try GPU())
        canvas.showsGrid = false
        for stroke in strokes { canvas.ink.add(stroke) }
        return canvas
    }

    func picture(_ canvas: Canvas, density: Double = 2) throws -> Bitmap {
        let screen = try Offscreen(canvas, size: size, density: density)
        try screen.settle()
        return screen.picture()
    }

    /// 来回绕圈、自己和自己交叉好几次的一笔，占满 box。
    func scribble(_ box: Box, tool: Tool = .pen, color: UInt32 = 0x1b1b1f, width: Double = 5, turns: Double = 5, count: Int = 160) -> Stroke {
        let points = (0..<count).map { i -> InkPoint in
            let t = Double(i) / Double(count - 1)
            let across: Double = 0.5 + 0.45 * sin(t * turns * 6.1) * (1 - 0.3 * t)
            let down: Double = 0.5 + 0.45 * cos(t * turns * 4.7)
            let pressure: Double = 0.2 + 0.6 * abs(sin(t * 9))
            return InkPoint(box.min.x + box.width * across, box.min.y + box.height * down, pressure)
        }
        var stroke = Stroke(points: points, tool: tool, color: color, width: width)
        stroke.tip = tool == .pen ? Outline.penTip : 4  // 和 Pen 写的一样
        return stroke
    }

    func check(_ name: String, _ stroke: Stroke, most: Int, far: Int) throws {
        for pixels in [0.7, 2.0, 5.3] {
            let canvas = try canvas([stroke])
            canvas.view.scale = pixels / 2
            let ours = try picture(canvas)
            let fine = Reference.draw([stroke], width: ours.width, height: ours.height, pixels: pixels, origin: Point(0, 0), fine: 8)
            let off = ours.difference(fine)
            XCTAssertLessThanOrEqual(off.most, most, "\(name)，\(pixels) 倍：\(off)")
            XCTAssertLessThanOrEqual(off.far, far, "\(name)，\(pixels) 倍：\(off)")
            XCTAssertLessThan(off.mean, 0.16, "\(name)，\(pixels) 倍：\(off)")
        }
    }

    func testAStrokeCoversExactlyItsOutline() throws {
        let wave = (0..<120).map { i -> InkPoint in
            let t = Double(i)
            return InkPoint(20 + t * 3, 150 + 90 * sin(t / 9), 0.3 + 0.3 * sin(t / 25))
        }
        // 拐弯的内侧，网页的轮廓自己和自己交叉：那几个像素里两条边各盖住的部分直接相加，会深一点
        try check("细笔", Stroke(points: wave, tool: .pen, color: 0x1b1b1f, width: 1.5), most: 60, far: 10)
        // 宽 10：钢笔用力时比线宽粗，再宽的话笔的半径就赶上弯的半径（8），内侧的边整段贴在一起
        try check("粗笔", Stroke(points: wave, tool: .pen, color: 0x1b1b1f, width: 10), most: 60, far: 10)
        try check("荧光笔", Stroke(points: wave, tool: .highlighter, color: 0xfed031, width: 18), most: 60, far: 10)
        try check("一个点", Stroke(points: [InkPoint(60, 50, 0.6)], tool: .pen, color: 0xe03131, width: 13), most: 20, far: 0)
        let turns = (0..<61).map { i -> InkPoint in
            let across = Double(i % 20 < 10 ? i % 20 : 20 - i % 20)
            return InkPoint(30 + across * 20, 30 + Double(i) * 1.2, 0.5)
        }
        try check("急转弯", Stroke(points: turns, tool: .pen, color: 0x1b1b1f, width: 8), most: 95, far: 40)
    }

    /// 笔迹和自己交叉的地方，四个角上的像素会深一点：两条边各盖住的部分直接相加，没有减去重叠的那一块。
    func testAStrokeCrossingItselfIsOffOnlyAtTheCrossings() throws {
        try check("交叉的细笔", scribble(Box(10, 10, 390, 270), width: 1.5), most: 125, far: 220)
        try check("交叉的荧光笔", scribble(Box(10, 10, 390, 270), tool: .highlighter, color: 0xfed031, width: 30, turns: 3), most: 40, far: 150)
    }

    #if os(macOS)
    /// 共用的标准样例（tests/fixtures/outlines）一条条画出来，和 CoreGraphics 按网页的画法画的比。
    func testTheAgreedSamplesLookAsThePageDrawsThem() throws {
        struct Samples: Decodable {
            struct Case: Decodable { let name: String, tool: String, w: Double, cut: Int, tip: Int?, p: [Double] }
            let cases: [Case]
        }
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("../../../tests/fixtures/outlines/samples.json")
        for one in try JSONDecoder().decode(Samples.self, from: Data(contentsOf: file)).cases {
            let points = stride(from: 0, to: one.p.count, by: 3).map { InkPoint(one.p[$0], one.p[$0 + 1], one.p[$0 + 2]) }
            var stroke = Stroke(points: points, tool: Tool(rawValue: one.tool)!, color: one.tool == "highlighter" ? 0xfed031 : 0x1b1b1f, width: one.w)
            stroke.cut = one.cut
            stroke.tip = one.tip ?? 0
            let box = try XCTUnwrap(stroke.shape()).box.grown(2)
            // 挪到画面里来，太大的缩到放得下
            let fit = min(1, size.x / box.width, size.y / box.height)
            let canvas = try canvas([stroke])
            canvas.view = Viewport(scale: fit, offset: (-box.min * fit).rounded(.toNearestOrAwayFromZero))
            let ours = try picture(canvas)
            let fine = Reference.draw([stroke], width: ours.width, height: ours.height, pixels: fit * 2, origin: canvas.view.offset * 2, fine: 8)
            let off = ours.difference(fine)
            XCTAssertLessThan(off.mean, 0.1, "\(one.name)：\(off)")
            XCTAssertLessThan(off.far, 130, "\(one.name)：\(off)")
        }
    }
    #endif

    /// 荧光笔涂过的黑字还是黑的，涂在钢笔上面、下面都是；往回折的地方深一层；黄色叠黄色不会变橙。
    func testTheHighlighterDoesNotWashOutWhatIsUnderIt() throws {
        let line = { (y: Double) in [InkPoint(20, y, 1), InkPoint(380, y, 1)] }
        let yellow = { (points: [InkPoint]) in Stroke(points: points, tool: .highlighter, color: 0xfed031, width: 40) }
        let black = Stroke(points: [InkPoint(100, 20, 1), InkPoint(100, 280, 1)], tool: .pen, color: 0x000000, width: 8)
        let red = Stroke(points: [InkPoint(200, 20, 1), InkPoint(200, 280, 1)], tool: .pen, color: 0xff3b30, width: 8)
        let there = (0...36).map { InkPoint(20 + Double($0) * 10, 220, 1) }
        let strokes = [black, red, yellow(line(60)), yellow(line(60)), yellow(there + there.reversed()), yellow(there)]
        let shown = try picture(canvas(strokes))
        XCTAssertEqual(shown.at(200, 120), [0, 0, 0])
        // 一层、两层、三层：蓝色那个通道从 255 往 0x31 走，每层剩两成；红色那个通道不变
        for (y, layers) in [(120, 2), (440, 3)] {
            let blue = 0x31 + (255 - 0x31) * pow(0.2, Double(layers))
            let got = shown.at(600, y)
            XCTAssertEqual(got[0], 0xfe, accuracy: 1)
            XCTAssertEqual(Double(got[2]), blue, accuracy: 2, "\(layers) 层")
        }
        // 红笔迹里比黄色深的通道不动
        XCTAssertEqual(shown.at(400, 120), [0xfe, 0x3b, 0x30])
        let off = shown.difference(Reference.draw(strokes, width: shown.width, height: shown.height, pixels: 2, origin: Point(0, 0)))
        XCTAssertLessThan(off.mean, 0.25, "\(off)") // iOS 15 的 CoreGraphics 取整差 1
        XCTAssertEqual(off.far, 0, "\(off)")
    }

    func testStrokesOnTopOfEachOtherKeepTheirOrder() throws {
        let colors: [UInt32] = [0xe03131, 0x1971c2, 0x2f9e44, 0xffd43b, 0x1b1b1f]
        let strokes = (0..<24).map { i -> Stroke in
            let box = Box(Double(i * 37 % 200), Double(i * 53 % 130), 200, 160)
            let width = Double(3 + i % 4 * 3)
            return scribble(box, tool: i % 5 == 2 ? .highlighter : .pen, color: colors[i % 5], width: width, turns: 2)
        }
        let ours = try picture(canvas(strokes))
        let theirs = Reference.draw(strokes, width: ours.width, height: ours.height, pixels: 2, origin: Point(0, 0))
        let off = ours.difference(theirs)
        // 每一笔的边缘各差一点点，十几笔叠起来会多一些
        XCTAssertLessThan(off.mean, 0.6, "\(off)")
        XCTAssertLessThan(Double(off.far), Double(ours.width * ours.height) * 0.002, "\(off)")
    }

    func testTheStrokeBeingWrittenLooksTheSameOnceItIsDone() throws {
        // 底下有字、有涂过的荧光笔。荧光笔不带格线比：格线穿过笔迹边缘的那几个像素，块里算不出真正的底色
        let below = [scribble(Box(0, 0, 400, 280), width: 4), scribble(Box(60, 40, 200, 200), tool: .highlighter, color: 0x34c759, width: 30, turns: 1)]
        for (tool, color, most) in [(Tool.marker, UInt32(0x1971c2), 2), (.highlighter, 0xfed031, 4)] {
            let stroke = scribble(Box(30, 30, 300, 220), tool: tool, color: color, width: 26)
            let done = try canvas(below + [stroke]), writing = try canvas(below)
            writing.writing = stroke
            for canvas in [done, writing] {
                canvas.showsGrid = tool == .marker
                canvas.view = Viewport(scale: 1.7, offset: Point(-40.3, 12.6))
            }
            let off = try picture(done).difference(picture(writing))
            XCTAssertLessThanOrEqual(off.most, most, "\(tool) 抬笔时画面不能变：\(off)")
        }
    }

    func testDraggingMovesThePictureWithoutRepaintingIt() throws {
        let strokes = (0..<30).map { i -> Stroke in
            let box = Box(Double(i % 6) * 60, Double(i / 6) * 50, 70, 60)
            return scribble(box, width: 3, turns: 1, count: 40)
        }
        let canvas = try canvas(strokes)
        let screen = try Offscreen(canvas, size: size, density: 2)
        try screen.settle()
        let before = screen.picture(), painted = canvas.ink.painted
        canvas.view.offset = Point(-37, -20)
        try screen.frame(.dragging)
        let after = screen.picture()
        XCTAssertLessThanOrEqual(canvas.ink.painted - painted, 2, "拖动不重画已有的块")
        for (x, y) in [(5, 9), (100, 120), (333, 401), (500, 300)] { XCTAssertEqual(after.at(x, y), before.at(x + 74, y + 40)) }
        XCTAssertNotEqual(after, before)
    }

    func testANewStrokeRepaintsOnlyTheTilesItTouches() throws {
        let canvas = try canvas([scribble(Box(0, 0, 400, 280))])
        let screen = try Offscreen(canvas, size: size, density: 2)
        try screen.settle()
        let painted = canvas.ink.painted
        let second = scribble(Box(20, 20, 60, 60), color: 0xe03131)
        canvas.ink.add(second)
        try screen.frame()
        XCTAssertEqual(canvas.ink.painted - painted, 1)
        let both = try self.canvas([scribble(Box(0, 0, 400, 280)), second])
        XCTAssertEqual(try picture(both), screen.picture(), "添一笔和从头画一样")
    }

    func testZoomingNeverShowsAGapAndEndsUpSharp() throws {
        // 整屏都被一笔盖住，缩放途中哪里没画出来都看得见
        let wall = Stroke(points: [InkPoint(-3000, 150, 1), InkPoint(3000, 150, 1)], tool: .pen, color: 0x2f9e44, width: 4000)
        let canvas = try canvas([wall])
        let screen = try Offscreen(canvas, size: size, density: 2)
        try screen.settle()
        for i in 0..<60 {
            canvas.view.zoom(by: i < 30 ? 1.06 : 0.93, at: Point(200, 140))
            try screen.frame(.zooming)
            let shown = screen.picture()
            for y in stride(from: 1, to: shown.height, by: 13) {
                for x in stride(from: 1, to: shown.width, by: 13) where shown.at(x, y) != [0x2f, 0x9e, 0x44] {
                    return XCTFail("第 \(i) 帧 (\(x), \(y)) 是 \(shown.at(x, y))")
                }
            }
        }
        try screen.settle()
        let fresh = try self.canvas([wall])
        fresh.view = canvas.view
        XCTAssertEqual(try picture(fresh), screen.picture())
    }

    /// 缩小到整块板都在眼前：几千笔挤在几块里，分几帧画，画完和一次画的一样。
    func testZoomingOutOverManyStrokesIsSpreadOverFrames() throws {
        let strokes = (0..<3000).map { i -> Stroke in
            let x = Double(i % 60) * 40, y = Double(i / 60) * 40
            return Stroke(points: (0..<6).map { InkPoint(x + Double($0) * 5, y + Double($0 * $0), 0.5) }, tool: i % 50 == 0 ? .highlighter : .pen,
                          color: 0xfed031, width: 6)
        }
        let canvas = try canvas(strokes)
        let screen = try Offscreen(canvas, size: size, density: 2)
        try screen.settle()
        canvas.view.scale = 0.15
        var frames = 0
        while try screen.frame(.zooming).more { frames += 1 }
        XCTAssertGreaterThan(frames, 3)
        XCTAssertLessThan(frames, 40)
        let fresh = try self.canvas(strokes)
        fresh.view = canvas.view
        XCTAssertEqual(try picture(fresh), screen.picture())
    }

    func testClearingLeavesTheBoardEmpty() throws {
        let canvas = try canvas([scribble(Box(0, 0, 400, 280))])
        _ = try picture(canvas)
        canvas.ink.clear()
        let empty = try picture(canvas)
        XCTAssertTrue(empty.bytes.allSatisfy { $0 == 255 })
    }

    func testTheGridIsWhereThePageDrawsIt() throws {
        let canvas = try canvas()
        canvas.showsGrid = true
        canvas.view.offset = Point(7, 3)
        let shown = try picture(canvas)
        // 竖线在 7、47、87 …，1 pt 宽，中心在 +0.5
        for x in [7, 47, 87] {
            XCTAssertEqual(shown.at(x * 2, 20), [0xd7, 0xdb, 0xe6])
            XCTAssertEqual(shown.at(x * 2 + 1, 20), [0xd7, 0xdb, 0xe6])
            XCTAssertEqual(shown.at(x * 2 + 2, 20), [255, 255, 255])
            XCTAssertEqual(shown.at(x * 2 - 1, 20), [255, 255, 255])
        }
        XCTAssertEqual(shown.at(30, 3 * 2), [0xd7, 0xdb, 0xe6])
    }
}

final class DocumentTests: XCTestCase {
    /// 三页：第一页左上角红、右下角蓝；第二页横放（旋转 90°）；第三页绿。
    func file() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).pdf")
        var objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Count 3 /Kids [3 0 R 5 0 R 7 0 R] >>"]
        for (box, rotate, ops) in [
            ("0 0 300 400", 0, "1 0 0 rg 0 350 50 50 re f 0 0 1 rg 250 0 50 50 re f"),
            ("0 0 300 400", 90, "1 0 0 rg 0 350 50 50 re f"),
            ("20 30 320 430", 0, "0 1 0 rg 20 380 50 50 re f"),
        ] {
            objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [\(box)] /Rotate \(rotate) /Contents \(objects.count + 2) 0 R /Resources << >> >>")
            objects.append("<< /Length \(ops.utf8.count) >>\nstream\n\(ops)\nendstream")
        }
        var out = "%PDF-1.4\n", offsets: [Int] = []
        for (i, body) in objects.enumerated() {
            offsets.append(out.utf8.count)
            out += "\(i + 1) 0 obj\n\(body)\nendobj\n"
        }
        let xref = out.utf8.count
        out += "xref\n0 \(objects.count + 1)\n0000000000 65535 f \n" + offsets.map { String(format: "%010d 00000 n \n", $0) }.joined()
        out += "trailer\n<< /Size \(objects.count + 1) /Root 1 0 R >>\nstartxref\n\(xref)\n%%EOF\n"
        try Data(out.utf8).write(to: url)
        addTeardownBlock { try FileManager.default.removeItem(at: url) }
        return url
    }

    let red = [255, 0, 0], blue = [0, 0, 255], green = [0, 255, 0], white = [255, 255, 255]

    func testPagesShowTheRightWayUpAndInOrder() throws {
        let canvas = Canvas(try GPU())
        let document = try Document(file(), gpu: canvas.gpu)
        canvas.document = document
        XCTAssertEqual(document.pages.boxes.map { [$0.width, $0.height] }, [[300, 400], [400, 300], [300, 400]])
        let screen = try Offscreen(canvas, size: Point(400, 400), density: 2)
        try screen.settle()
        XCTAssertTrue(document.isSharp(canvas.view.visible(Point(400, 400)), pixels: 2))
        var shown = screen.picture()
        // 第一页比第二页窄，左右各空 50
        XCTAssertEqual(shown.at(100 + 10, 10), red)
        XCTAssertEqual(shown.at(100 + 98, 98), red)
        XCTAssertEqual(shown.at(100 + 102, 10), white)
        XCTAssertEqual(shown.at(100 + 590, 790), blue)
        XCTAssertNotEqual(shown.at(40, 300), white, "纸外不是白的")

        canvas.view.offset.y = -424
        try screen.settle()
        shown = screen.picture()
        XCTAssertEqual(shown.at(790, 10), red, "顺时针转 90° 之后左上角到了右上角")
        XCTAssertEqual(shown.at(10, 10), white)

        canvas.view.offset.y = -424 - 324
        try screen.settle()
        XCTAssertEqual(screen.picture().at(110, 10), green, "页面范围不从 0 开始")
    }

    func testZoomedFarInThePictureStaysSharpAndInPlace() throws {
        let canvas = Canvas(try GPU())
        let document = try Document(file(), gpu: canvas.gpu)
        canvas.document = document
        let size = Point(400, 400)
        canvas.view = Viewport(scale: 8, offset: Point(-50 * 8 - 250 * 8 + 200, -350 * 8 + 200))
        let screen = try Offscreen(canvas, size: size, density: 2)
        try screen.settle()
        XCTAssertTrue(document.isSharp(canvas.view.visible(size), pixels: 16))
        // 蓝块的左上角正好在屏幕中间，边缘一个像素都不糊
        let shown = screen.picture()
        XCTAssertEqual(shown.at(398, 398), white)
        XCTAssertEqual(shown.at(401, 401), blue)
        XCTAssertEqual(shown.at(398, 500), white)
        XCTAssertLessThan(document.bytes, 100 << 20)
    }

    func testAFileThatIsNotAPDFIsRefused() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).pdf")
        try Data("hello".utf8).write(to: url)
        defer { try? FileManager.default.removeItem(at: url) }
        XCTAssertThrowsError(try Document(url, gpu: GPU()))
    }
}
