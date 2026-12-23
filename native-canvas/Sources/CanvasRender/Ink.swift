import CanvasCore
import Metal

/// 在显存里的一笔。
struct Placed {
    let buffer: MTLBuffer
    let offset: Int
    let count: Int
    let shape: Shape
    let color: SIMD4<Float>

    init?(_ stroke: Stroke, _ shape: Shape, in store: EdgeStore) {
        guard let (buffer, offset) = store.add(shape.edges) else { return nil }
        (self.buffer, self.offset, count) = (buffer, offset, shape.edges.count)
        color = premultiplied(stroke.color, stroke.tool.alpha)
        var bare = shape
        bare.edges = [] // 已经在显存里了，内存里不留第二份
        self.shape = bare
    }

    /// 世界原点在目标里的 origin（像素）处、放大 scale 倍时，墨迹占的像素范围。
    func pixels(scale: Double, origin: Point) -> Box {
        let box = Box(min: shape.box.min * scale + origin, max: shape.box.max * scale + origin)
        return Box(min: box.min.rounded(.down), max: box.max.rounded(.up))
    }

    /// 把覆盖率加进当前目标。
    func accumulate(_ encoder: MTLRenderCommandEncoder, scale: Double, origin: Point, size: SIMD2<Float>, channel: Int) {
        let shift = shape.box.min * scale + origin
        let segments = shape.segments(scale: scale)
        var mask = SIMD4<Float>(0, 0, 0, 0)
        mask[channel] = 1
        var args = StrokeArgs(shift: SIMD2<Float>(shift), scale: Float(scale), segments: Float(segments), size: size, channel: mask)
        encoder.setVertexBuffer(buffer, offset: offset, index: 0)
        encoder.setVertexBytes(&args, length: MemoryLayout<StrokeArgs>.stride, index: 1)
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: segments * 6, instanceCount: count)
    }

    func cover(_ quads: Quads, _ box: Box, coverage: MTLTexture, at origin: Point, channel: Int) {
        var mask = SIMD4<Float>(0, 0, 0, 0)
        mask[channel] = 1
        quads.draw(quads.gpu.cover, QuadArgs(box: box.floats, size: quads.size, origin: SIMD2<Float>(origin), color: color, channel: mask), coverage)
    }
}

/// 笔迹的边放在几个大块显存里，不一笔开一块。
final class EdgeStore {
    let device: MTLDevice
    let block: Int
    private var current: MTLBuffer?
    private var used = 0
    private(set) var bytes = 0

    init(_ device: MTLDevice, block: Int = 4 << 20) {
        self.device = device
        self.block = block
    }

    func add(_ edges: [Edge]) -> (MTLBuffer, Int)? {
        let length = edges.count * MemoryLayout<Edge>.stride
        if current == nil || used + length > current!.length {
            current = device.makeBuffer(length: max(block, length), options: .storageModeShared)
            used = 0
            bytes += current?.length ?? 0
        }
        guard let current = current else { return nil }
        edges.withUnsafeBytes { current.contents().advanced(by: used).copyMemory(from: $0.baseAddress!, byteCount: length) }
        defer { used += (length + 255) & ~255 } // 模拟器要求偏移是 256 的倍数
        return (current, used)
    }
}

/// 写好的笔迹。画成一块块 512 像素见方的贴图留着，拖动时只挪贴图，写完一笔只在它碰到的那几块上添。
public final class InkLayer {
    struct Tile {
        let texture: MTLTexture
        /// 前多少笔已经画进来了
        var drawn: Int
    }

    /// 按某个比例画的一套。
    struct Level {
        let pixels: Double
        var tiles: [TileKey: Tile] = [:]
    }

    let gpu: GPU
    private var store: EdgeStore
    private(set) var strokes: [Placed] = []
    private var level: Level?
    /// 缩放之后新的一套没画完时，先拿旧的那套放大缩小顶着
    private var before: Level?
    private var spare: [MTLTexture] = []
    private var coverage: MTLTexture?

    /// 画过几块，给测试和角上的数字用
    public private(set) var painted = 0
    public var count: Int { strokes.count }
    public var bytes: Int { store.bytes + tileCount * TileKey.size * TileKey.size * 4 }
    var tileCount: Int { (level?.tiles.count ?? 0) + (before?.tiles.count ?? 0) + spare.count }

    /// 缩放还在动时，旧的一套放大缩小到这个范围里都不重画
    static let stretch = 0.6...1.7
    /// 缩放后一帧最多补几块，别把一帧拖长
    static let perFrame = 6

    public init(_ gpu: GPU) {
        self.gpu = gpu
        store = EdgeStore(gpu.device)
    }

    public func add(_ stroke: Stroke) {
        guard let shape = stroke.shape(), let placed = Placed(stroke, shape, in: store) else { return }
        strokes.append(placed)
    }

    public func clear() {
        strokes = []
        store = EdgeStore(gpu.device)
        for old in [level, before] { spare += old?.tiles.values.map(\.texture) ?? [] }
        level = nil
        before = nil
    }

    /// 上屏之前：把看得见的块补齐。还有没补完的返回 true，下一帧接着来。
    func prepare(_ visible: Box, pixels: Double, zooming: Bool, _ commands: MTLCommandBuffer) throws -> Bool {
        if let now = level, now.pixels != pixels, !(zooming && InkLayer.stretch.contains(pixels / now.pixels)) {
            // 旧的那套还没补完，就还留着更早、更完整的那套
            if before == nil || isComplete(now, visible) {
                spare += before?.tiles.values.map(\.texture) ?? []
                before = now
            } else {
                spare += now.tiles.values.map(\.texture)
            }
            level = nil
        }
        var now = level ?? Level(pixels: pixels)
        defer { level = now }

        let wanted = TileKey.covering(visible, pixels: now.pixels)
        var left = before == nil ? Int.max : InkLayer.perFrame
        for key in wanted where now.tiles[key] == nil || now.tiles[key]!.drawn < strokes.count {
            if now.tiles[key] == nil {
                guard left > 0 else { continue }
                left -= 1
            }
            try paint(key, &now, commands)
        }
        let missing = wanted.contains { now.tiles[$0] == nil }
        if !missing {
            spare += before?.tiles.values.map(\.texture) ?? []
            before = nil
        }

        // 外面多画一圈，拖过去时已经有了；一帧只画两块
        let side = Double(TileKey.size) / now.pixels
        var more = false
        if !missing && !zooming {
            let ring = TileKey.covering(visible.grown(side), pixels: now.pixels).filter { now.tiles[$0] == nil }
            for key in ring.prefix(2) { try paint(key, &now, commands) }
            more = ring.count > 2
        }
        let keep = Set(TileKey.covering(visible.grown(side * 2), pixels: now.pixels))
        for (key, tile) in now.tiles where !keep.contains(key) {
            spare.append(tile.texture)
            now.tiles[key] = nil
        }
        if spare.count > wanted.count { spare.removeLast(spare.count - wanted.count) }
        return missing || more
    }

    private func isComplete(_ level: Level, _ visible: Box) -> Bool {
        TileKey.covering(visible, pixels: level.pixels).allSatisfy { level.tiles[$0] != nil }
    }

    /// 把一块补到最新：没有就从头画，有就只画新添的几笔。
    private func paint(_ key: TileKey, _ level: inout Level, _ commands: MTLCommandBuffer) throws {
        let side = Double(TileKey.size), size = SIMD2<Float>(repeating: Float(side))
        let area = key.box(pixels: level.pixels)
        let origin = Point(-Double(key.x) * side, -Double(key.y) * side)
        let old = level.tiles[key]
        let texture = try old?.texture ?? spare.popLast() ?? gpu.texture(TileKey.size, TileKey.size)
        // 多留一个像素：边缘的抗锯齿会超出包围盒
        let fresh = strokes[(old?.drawn ?? 0)...].filter { $0.shape.box.grown(1 / level.pixels).meets(area) }
        level.tiles[key] = Tile(texture: texture, drawn: strokes.count)
        if old != nil && fresh.isEmpty { return }
        painted += 1

        let boxes = fresh.map { stroke -> Box in
            let box = stroke.pixels(scale: level.pixels, origin: origin)
            return Box(min: pointwiseMax(box.min, Point(0, 0)), max: pointwiseMin(box.max, Point(side, side)))
        }
        let slots = Passes.plan(boxes.map { Cells($0, in: Point(side, side)) })
        let coverage = try self.coverage ?? gpu.texture(TileKey.size, TileKey.size, .rgba16Float)
        self.coverage = coverage
        var clear: MTLClearColor? = old == nil ? .some(.none) : nil
        let passes = (slots.map(\.pass).max() ?? -1) + 1
        if passes == 0 {
            commands.makeRenderCommandEncoder(descriptor: gpu.pass(texture, clear: clear))?.endEncoding()
        }
        for pass in 0..<passes {
            guard let adding = commands.makeRenderCommandEncoder(descriptor: gpu.pass(coverage, clear: .some(.none))) else { return }
            adding.setRenderPipelineState(gpu.edges)
            for (i, slot) in slots.enumerated() where slot.pass == pass {
                fresh[i].accumulate(adding, scale: level.pixels, origin: origin, size: size, channel: slot.channel)
            }
            adding.endEncoding()
            guard let colouring = commands.makeRenderCommandEncoder(descriptor: gpu.pass(texture, clear: clear)) else { return }
            clear = nil
            let quads = Quads(gpu: gpu, encoder: colouring, size: size)
            for (i, slot) in slots.enumerated() where slot.pass == pass && boxes[i].width > 0 && boxes[i].height > 0 {
                fresh[i].cover(quads, boxes[i], coverage: coverage, at: Point(0, 0), channel: slot.channel)
            }
            colouring.endEncoding()
        }
    }

    /// 贴到目标上。origin 是世界原点在目标里的像素位置，pixels 是现在的比例。
    func draw(_ quads: Quads, _ visible: Box, pixels: Double, origin: Point) {
        guard let level = level else { return }
        func put(_ tile: Tile, _ key: TileKey, of level: Level, within part: Box?) {
            let whole = key.box(pixels: level.pixels)
            var shown = whole
            if let part = part {
                shown = Box(min: pointwiseMax(whole.min, part.min), max: pointwiseMin(whole.max, part.max))
                guard shown.width > 0, shown.height > 0 else { return }
            }
            let place = Box(min: shown.min * pixels + origin, max: shown.max * pixels + origin)
            let cut = Box(min: (shown.min - whole.min) / whole.width, max: (shown.max - whole.min) / whole.width)
            quads.image(tile.texture, place, part: cut, exact: level.pixels == pixels)
        }
        for key in TileKey.covering(visible, pixels: level.pixels) {
            if let tile = level.tiles[key] {
                put(tile, key, of: level, within: nil)
            } else if let before = before {
                let hole = key.box(pixels: level.pixels)
                for old in TileKey.covering(hole, pixels: before.pixels) {
                    if let tile = before.tiles[old] { put(tile, old, of: before, within: hole) }
                }
            }
        }
    }
}

/// 正在写的那一笔：每帧整笔重算、重画，只画它的包围盒那么大。
final class LiveInk {
    let gpu: GPU
    private var coverage: MTLTexture?
    private var placed: Placed?
    private var box = Box(0, 0, 0, 0)

    init(_ gpu: GPU) { self.gpu = gpu }

    /// 先画覆盖率。origin、size 同上。
    func prepare(_ stroke: Stroke?, pixels: Double, origin: Point, size: Point, _ commands: MTLCommandBuffer) throws {
        placed = nil
        guard let stroke = stroke, let shape = stroke.shape(),
              let made = Placed(stroke, shape, in: EdgeStore(gpu.device, block: 0)) else { return }
        let all = made.pixels(scale: pixels, origin: origin)
        box = Box(min: pointwiseMax(all.min, Point(0, 0)), max: pointwiseMin(all.max, size))
        guard box.width > 0, box.height > 0 else { return }
        // 贴图按 256 一档，不跟着笔迹一点点长
        let width = (Int(box.width) + 255) & ~255, height = (Int(box.height) + 255) & ~255
        if coverage == nil || coverage!.width != width || coverage!.height != height {
            coverage = try gpu.texture(width, height, .r16Float)
        }
        guard let encoder = commands.makeRenderCommandEncoder(descriptor: gpu.pass(coverage!, clear: .some(.none))) else { return }
        encoder.setRenderPipelineState(gpu.edgesAlone)
        made.accumulate(encoder, scale: pixels, origin: origin - box.min, size: SIMD2<Float>(Float(width), Float(height)), channel: 0)
        encoder.endEncoding()
        placed = made
    }

    func draw(_ quads: Quads) {
        guard let placed = placed, let coverage = coverage else { return }
        placed.cover(quads, box, coverage: coverage, at: box.min, channel: 0)
    }
}
