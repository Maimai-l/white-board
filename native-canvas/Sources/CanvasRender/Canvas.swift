import CanvasCore
import Metal

/// 画布：底色或一页页的 PDF、写好的笔迹、正在写的一笔。画到哪张贴图上由外面给，App、测试、量性能用的是同一份。
public final class Canvas {
    static let paper: UInt32 = 0xffffff
    static let outside: UInt32 = 0xe5e5ea
    static let line: UInt32 = 0xd7dbe6
    static let shadow: UInt32 = 0x3c3c43
    static let gridStep = 40.0

    public let gpu: GPU
    public let ink: InkLayer
    let live: LiveInk
    public var view = Viewport()
    /// 正在写的一笔，含预测的点
    public var writing: Stroke?
    public var document: Document?
    public var showsGrid = true
    /// 荧光笔要读底下的颜色时，底下的先画在这两张里，再贴到屏幕上。没有荧光笔就直接画到屏幕上
    private var below: [MTLTexture] = []
    private var lastTop = 0.0
    private var down = true

    public init(_ gpu: GPU) {
        self.gpu = gpu
        ink = InkLayer(gpu)
        live = LiveInk(gpu)
    }

    /// 手还在做什么。
    public enum Motion { case still, dragging, zooming }

    /// 画一帧。target 是 size（pt）× density 那么大。还有没画完的（缩放后要补的笔迹、外面那一圈）返回 true：下一帧接着画。
    @discardableResult
    public func draw(into target: MTLTexture, size: Point, density: Double, motion: Motion, _ commands: MTLCommandBuffer) throws -> Bool {
        let pixels = view.scale * density
        // 位置取整到像素，拖动时笔迹和页图才不会发虚
        let origin = (view.offset * density).rounded(.toNearestOrAwayFromZero)
        let whole = Point(Double(target.width), Double(target.height))
        let visible = Box(min: (Point(0, 0) - origin) / pixels, max: (whole - origin) / pixels)

        if let document = document {
            if abs(visible.min.y - lastTop) > 1e-6 { down = visible.min.y > lastTop }
            lastTop = visible.min.y
            document.want(document.pages.wanted(visible, pixels: pixels, moving: motion != .still, down: down))
        }
        let more = try ink.prepare(visible, pixels: pixels, zooming: motion == .zooming, commands)
        try live.prepare(writing, pixels: pixels, origin: origin, size: whole, commands)

        let color = premultiplied(document == nil ? Canvas.paper : Canvas.outside, 1)
        let clear = MTLClearColor(red: Double(color.x), green: Double(color.y), blue: Double(color.z), alpha: 1)
        var used = 0
        /// 画一遍；last 是直接画到目标上，不是的话画到别处，返回它给下一遍读
        func step(last: Bool, _ body: (Quads) -> Void) throws -> MTLTexture? {
            let into = last ? target : try room(used, like: target)
            used += 1
            guard let encoder = commands.makeRenderCommandEncoder(descriptor: gpu.pass(into, clear: clear)) else {
                throw GPUError(description: "开不了绘制")
            }
            body(Quads(gpu: gpu, encoder: encoder, size: SIMD2<Float>(whole)))
            encoder.endEncoding()
            return last ? nil : into
        }
        let all = Box(min: Point(0, 0), max: whole)
        func backdrop(_ quads: Quads) {
            if let document = document {
                drawPages(document, quads, visible, pixels: pixels, origin: origin, density: density)
            } else if showsGrid {
                drawGrid(quads, whole, origin: origin, density: density)
            }
        }
        let paper = ink.highlights(visible) ? try step(last: false, backdrop) : nil
        let written = try step(last: !live.highlights) { quads in
            if let paper = paper { quads.image(paper, all, exact: true) } else { backdrop(quads) }
            ink.draw(quads, visible, pixels: pixels, origin: origin, under: paper)
            if !live.highlights { live.draw(quads, under: nil) }
        }
        if let written = written {
            _ = try step(last: true) { quads in
                quads.image(written, all, exact: true)
                live.draw(quads, under: written)
            }
        }
        return more
    }

    private func room(_ index: Int, like target: MTLTexture) throws -> MTLTexture {
        if index < below.count, below[index].width == target.width, below[index].height == target.height { return below[index] }
        let made = try gpu.texture(target.width, target.height)
        if index < below.count { below[index] = made } else { below.append(made) }
        return made
    }

    private func drawGrid(_ quads: Quads, _ whole: Point, origin: Point, density: Double) {
        // 缩小时把格子逐级合并，和网页一样
        var step = Canvas.gridStep * view.scale
        while step < 14 { step *= 2 }
        let width = max(0.5, min(1, view.scale))
        quads.draw(gpu.grid, QuadArgs(box: Box(min: Point(0, 0), max: whole).floats, size: quads.size, origin: SIMD2<Float>(origin / density),
                                      color: premultiplied(Canvas.line, 1), channel: SIMD4<Float>(Float(step), Float(width), Float(density), 0)))
    }

    private func drawPages(_ document: Document, _ quads: Quads, _ visible: Box, pixels: Double, origin: Point, density: Double) {
        func place(_ box: Box) -> Box { Box(min: (box.min * pixels + origin).rounded(.toNearestOrAwayFromZero), max: (box.max * pixels + origin).rounded(.toNearestOrAwayFromZero)) }
        let blur = 16 * density
        for page in document.pages.visible(visible.grown(blur / pixels)) {
            let sheet = place(document.pages.boxes[page])
            let around = Box(min: sheet.min - blur, max: sheet.max + blur)
            quads.draw(gpu.shadow, QuadArgs(box: around.floats, size: quads.size, origin: SIMD2<Float>(Float(blur), 0),
                                            color: premultiplied(Canvas.shadow, 0.2), channel: sheet.floats))
            quads.fill(sheet, premultiplied(Canvas.paper, 1))
            // 先铺小图，再铺清楚的，放得很大时最后铺眼前那一片
            let images = document.ready.filter { $0.key.page == page }.sorted { a, b in
                func rank(_ kind: PageImage.Kind) -> Int { kind == .small ? 0 : kind == .whole ? 1 : 2 }
                return (rank(a.key.kind), a.key.pixels) < (rank(b.key.kind), b.key.pixels)
            }
            for (image, texture) in images {
                let exact = image.pixels == pixels
                var box = place(document.pages.place(image))
                if exact && image.kind == .part {
                    // 逐像素对上：大小按图片自己的，不另外取整
                    box = Box(sheet.min.x + Double(image.x), sheet.min.y + Double(image.y), Double(image.width), Double(image.height))
                }
                quads.image(texture, box, exact: exact && box.width == Double(image.width) && box.height == Double(image.height))
            }
        }
    }
}
