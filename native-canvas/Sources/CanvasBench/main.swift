import CanvasCore
import CanvasReference
import CanvasRender
import CoreGraphics
import Foundation

// 在 Mac 上不开窗口地量和画：
//
//     swift run -c release CanvasBench materials 输出目录
//
// CoreGraphics 要连进来，否则命令行程序拿不到显卡（MTLCreateSystemDefaultDevice 返回 nil）。
_ = CGMainDisplayID()

func milliseconds(_ values: [Double]) -> String {
    let sorted = values.sorted()
    func at(_ q: Double) -> String { String(format: "%.2f", sorted[Int(Double(sorted.count - 1) * q)] * 1000) }
    return "中位 \(at(0.5))，95% \(at(0.95))，最长 \(at(1)) ms"
}

func run() throws {
    guard CommandLine.arguments.count == 3 else { throw GPUError(description: "用法：CanvasBench 材料目录 输出目录") }
    let materials = URL(fileURLWithPath: CommandLine.arguments[1]), out = URL(fileURLWithPath: CommandLine.arguments[2])
    try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
    let gpu = try GPU()
    print("显卡 \(gpu.device.name)")

    // 11 英寸 iPad Pro 横屏
    let size = Point(1194, 834), density = 2.0
    let strokes = try InkFile.read(Data(contentsOf: materials.appendingPathComponent("写满笔迹.ink")))
    var began = Date()
    let shapes = strokes.compactMap { $0.shape() }
    let bounds = shapes.dropFirst().reduce(shapes[0].box) { $0.joined($1.box) }
    print(String(format: "%d 笔算轮廓 %.0f ms，%d 段边，范围 %.0f × %.0f", strokes.count, -began.timeIntervalSinceNow * 1000,
                 shapes.reduce(0) { $0 + $1.edges.count }, bounds.width, bounds.height))

    let canvas = Canvas(gpu)
    for stroke in strokes { canvas.ink.add(stroke) }
    let screen = try Offscreen(canvas, size: size, density: density)

    func fresh(_ scale: Double) throws -> Offscreen {
        let canvas = Canvas(gpu)
        for stroke in strokes { canvas.ink.add(stroke) }
        canvas.view.scale = scale
        return try Offscreen(canvas, size: size, density: density)
    }
    for scale in [0.6, 1, 2, 4] {
        let times = try (0..<5).map { _ in try fresh(scale).frame() }
        print("  放大 \(scale) 倍从头画一屏：主线程 \(milliseconds(times.map(\.cpu)))；显卡 \(milliseconds(times.map(\.gpu)))")
    }

    canvas.view.scale = 1
    try screen.settle()
    try screen.picture().write(to: out.appendingPathComponent("ink.png"))
    // 和 CoreGraphics 比：同样的笔迹、同样的位置，去掉格线
    let paper = Canvas(gpu)
    paper.showsGrid = false
    for stroke in strokes { paper.ink.add(stroke) }
    let bare = try Offscreen(paper, size: size, density: density)
    try bare.settle()
    let ours = bare.picture()
    let theirs = Reference.draw(strokes, width: ours.width, height: ours.height, pixels: density, origin: Point(0, 0))
    let off = ours.difference(theirs)
    print("  和 CoreGraphics 画的比：最多差 \(off.most)，平均差 \(String(format: "%.3f", off.mean))，差得明显的像素 \(off.far)")
    try theirs.write(to: out.appendingPathComponent("ink-coregraphics.png"))

    var times: [(cpu: Double, gpu: Double)] = []
    for i in 0..<240 {
        canvas.view.offset = Point(-Double(i) * 2.5, -Double(i) * 3)
        let t = try screen.frame(.dragging)
        times.append((t.cpu, t.gpu))
    }
    print("  拖动 240 帧：主线程 \(milliseconds(times.map(\.cpu)))；显卡 \(milliseconds(times.map(\.gpu)))")

    times = []
    canvas.view = Viewport()
    try screen.settle()
    for i in 0..<240 {
        let step = i < 120 ? 1.012 : 1 / 1.012
        canvas.view.zoom(by: step, at: Point(600, 400))
        let t = try screen.frame(.zooming)
        times.append((t.cpu, t.gpu))
    }
    print("  双指缩放 240 帧（1 → 4 倍 → 1）：主线程 \(milliseconds(times.map(\.cpu)))；显卡 \(milliseconds(times.map(\.gpu)))")

    // 在写满的板上写：一条横跨半屏的长线，120 帧，每帧 2 个采样加 3 个预测
    times = []
    canvas.view = Viewport()
    try screen.settle()
    func sample(_ n: Double) -> PenSample {
        PenSample(time: n / 240, at: Point(100 + n * 3.5, 400 + sin(n / 12) * 60), pressure: 0.3 + 0.2 * sin(n / 20))
    }
    var pen = Pen(sample(0), view: canvas.view, tool: .pen, color: 0xe03131, width: 5, limits: nil)
    for i in 1...120 {
        let n = Double(i * 2)
        pen.move(sample(n - 1), view: canvas.view)
        pen.move(sample(n), view: canvas.view)
        let start = Date()
        canvas.writing = pen.shown(predicted: [sample(n + 1), sample(n + 2), sample(n + 3)], view: canvas.view)
        let t = try screen.frame()
        times.append((min(-start.timeIntervalSinceNow, t.cpu), t.gpu))
    }
    print("  写一笔长线 120 帧：主线程 \(milliseconds(times.map(\.cpu)))；显卡 \(milliseconds(times.map(\.gpu)))")
    try screen.picture().write(to: out.appendingPathComponent("writing.png"))
    let before = canvas.ink.painted
    canvas.writing = nil
    canvas.ink.add(pen.lift(sample(241), view: canvas.view))
    let last = try screen.frame()
    print(String(format: "  抬笔那一帧：重画 %d 块，主线程 %.2f ms，显卡 %.2f ms", canvas.ink.painted - before, last.cpu * 1000, last.gpu * 1000))
    print("  笔迹占显存 \(canvas.ink.bytes >> 20) MB")

    // PDF
    began = Date()
    let document = try Document(materials.appendingPathComponent("40 页论文.pdf"), gpu: gpu)
    print(String(format: "PDF 打开 %.0f ms，%d 页", -began.timeIntervalSinceNow * 1000, document.pages.boxes.count))
    let reading = Canvas(gpu)
    reading.document = document
    reading.view.fitWidth(document.pages.bounds, size)
    let book = try Offscreen(reading, size: size, density: density)
    try book.settle()
    print(String(format: "  清楚的一页画 %.0f ms，页图占 %d MB", document.lastRender * 1000, document.bytes >> 20))
    try book.picture().write(to: out.appendingPathComponent("pdf.png"))

    // 按真实时间翻：每秒 6000 pt 滑 3 秒，看有几帧露出还没有图的页
    times = []
    var blank = 0
    let start = Date()
    var frames = 0
    while -start.timeIntervalSinceNow < 3 {
        reading.view.offset.y = start.timeIntervalSinceNow * 6000
        reading.view.clamp(to: document.pages.bounds, size)
        let t = try book.frame(.dragging)
        times.append((t.cpu, t.gpu))
        if document.pages.visible(reading.view.visible(size)).contains(where: { !document.hasImage($0) }) { blank += 1 }
        frames += 1
        let next = start.addingTimeInterval(Double(frames) / 120)
        while Date() < next { RunLoop.main.run(mode: .default, before: next) }
    }
    print("  快速翻页 \(times.count) 帧：主线程 \(milliseconds(times.map(\.cpu)))；显卡 \(milliseconds(times.map(\.gpu)))；露白的帧 \(blank)")
    let stopped = Date()
    while !document.isSharp(reading.view.visible(size), pixels: reading.view.scale * density) {
        try book.frame()
        RunLoop.main.run(mode: .default, before: Date(timeIntervalSinceNow: 0.002))
    }
    print(String(format: "  停下后 %.0f ms 变清楚", -stopped.timeIntervalSinceNow * 1000))
    reading.view.zoom(by: 4, at: Point(300, 300))
    try book.settle()
    try book.picture().write(to: out.appendingPathComponent("pdf-zoomed.png"))
    print("  放大 4 倍后页图占 \(document.bytes >> 20) MB")
}

do {
    try run()
} catch {
    FileHandle.standardError.write(Data("\(error)\n".utf8))
    exit(1)
}
