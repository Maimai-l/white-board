import CanvasCore
import Metal

/// 在显存里的一笔。
struct Placed {
    let buffer: MTLBuffer
    let offset: Int
    let shape: Shape
    /// 荧光笔要读底下的颜色，颜色不预乘
    let highlights: Bool
    let color: SIMD4<Float>

    init?(_ stroke: Stroke, _ shape: Shape, in store: EdgeStore) {
        guard let (buffer, offset) = store.add(shape.edges) else { return nil }
        (self.buffer, self.offset) = (buffer, offset)
        highlights = stroke.tool == .highlighter
        color = highlights ? plain(stroke.color, stroke.alpha) : premultiplied(stroke.color, stroke.alpha)
        var bare = shape
        bare.edges = [] // 已经在显存里了，内存里不留第二份
        self.shape = bare
    }

    /// 世界原点在目标里的 origin（像素）处、放大 scale 倍时，墨迹占的像素范围。
    func pixels(scale: Double, origin: Point) -> Box {
        let box = Box(min: shape.box.min * scale + origin, max: shape.box.max * scale + origin)
        return Box(min: box.min.rounded(.down), max: box.max.rounded(.up))
    }

    /// 一遍最多画四层，层数多的分几份。
    var parts: [Range<Int>] {
        stride(from: 0, to: shape.layers.count, by: Passes.channels).map { $0..<min($0 + Passes.channels, shape.layers.count) }
    }

    /// 把几层的覆盖率加进当前目标，一层一个通道。
    func accumulate(_ encoder: MTLRenderCommandEncoder, _ part: Range<Int>, _ channels: [Int], scale: Double, origin: Point, size: SIMD2<Float>) {
        let shift = shape.box.min * scale + origin
        let segments = shape.segments(scale: scale)
        encoder.setVertexBuffer(buffer, offset: offset, index: 0)
        for (layer, channel) in zip(part, channels) {
            let edges = shape.layers[layer]
            var args = StrokeArgs(shift: SIMD2<Float>(shift), scale: Float(scale), segments: Float(segments), size: size,
                                  first: Float(edges.lowerBound), channel: mask([channel]))
            encoder.setVertexBytes(&args, length: MemoryLayout<StrokeArgs>.stride, index: 1)
            encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: segments * 6, instanceCount: edges.count)
        }
    }

    /// 上色要的参数。at 是覆盖率图的左上角在目标里的位置。
    func paint(_ box: Box, _ channels: [Int], size: SIMD2<Float>, at origin: Point = Point(0, 0)) -> QuadArgs {
        QuadArgs(box: box.floats, size: size, origin: SIMD2<Float>(origin), color: color, channel: mask(channels))
    }
}

/// 用到的通道是 1，其余是 0。
private func mask(_ channels: [Int]) -> SIMD4<Float> {
    var out = SIMD4<Float>(0, 0, 0, 0)
    for channel in channels { out[channel] = 1 }
    return out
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
        /// 荧光笔对底下做了什么，见 Shaders.swift。没有荧光笔的块不建
        var shine: MTLTexture?
        /// 前多少笔已经画进来了
        var drawn: Int
        /// 从头画完过一遍，可以贴了。笔迹多的块分几帧画，没画完时先不贴
        var ready: Bool
        var textures: [MTLTexture] { [texture, shine].compactMap { $0 } }
    }

    /// 按某个比例画的一套。
    struct Level {
        let pixels: Double
        var tiles: [TileKey: Tile] = [:]
        var textures: [MTLTexture] { tiles.values.flatMap(\.textures) }
        func isReady(_ key: TileKey) -> Bool { tiles[key]?.ready == true }
    }

    let gpu: GPU
    private var store: EdgeStore
    private(set) var strokes: [Placed] = []
    private var level: Level?
    /// 缩放之后新的一套没画完时，先拿旧的那套放大缩小顶着
    private var before: Level?
    private var spare: [MTLTexture] = []
    private var coverage: MTLTexture?
    /// 画荧光笔时，块里原来的样子拷到这里读
    private var under: (ink: MTLTexture, shine: MTLTexture)?

    /// 画过几块，给测试和角上的数字用
    public private(set) var painted = 0
    public var count: Int { strokes.count }
    public var bytes: Int { store.bytes + tileCount * TileKey.size * TileKey.size * 4 }
    var tileCount: Int { (level?.textures.count ?? 0) + (before?.textures.count ?? 0) + spare.count }

    /// 缩放还在动时，旧的一套放大缩小到这个范围里都不重画
    static let stretch = 0.6...1.7
    /// 有旧的那套顶着时，一帧最多往新的块里画多少笔，别把一帧拖长
    static let perFrame = 600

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
        for old in [level, before] { spare += old?.textures ?? [] }
        level = nil
        before = nil
    }

    /// 上屏之前：把看得见的块补齐。还有没补完的返回 true，下一帧接着来。
    func prepare(_ visible: Box, pixels: Double, zooming: Bool, _ commands: MTLCommandBuffer) throws -> Bool {
        if let now = level, now.pixels != pixels, !(zooming && InkLayer.stretch.contains(pixels / now.pixels)) {
            // 旧的那套还没补完，就还留着更早、更完整的那套
            if before == nil || isComplete(now, visible) {
                spare += before?.textures ?? []
                before = now
            } else {
                spare += now.textures
            }
            level = nil
        }
        var now = level ?? Level(pixels: pixels)
        defer { level = now }

        let wanted = TileKey.covering(visible, pixels: now.pixels)
        var left = before == nil ? Int.max : InkLayer.perFrame
        for key in wanted where left > 0 || now.isReady(key) {
            // 画好的块只差刚写的几笔，马上补上；没画好的按这一帧还剩多少来
            left -= try paint(key, &now, now.isReady(key) ? .max : left, commands)
        }
        let missing = wanted.contains { !now.isReady($0) }
        if !missing {
            spare += before?.textures ?? []
            before = nil
        }

        // 外面多画一圈，拖过去时已经有了
        let side = Double(TileKey.size) / now.pixels
        var more = false
        if !missing && !zooming {
            let ring = TileKey.covering(visible.grown(side), pixels: now.pixels).filter { !now.isReady($0) }
            left = InkLayer.perFrame
            for key in ring.prefix(2) where left > 0 { left -= try paint(key, &now, left, commands) }
            more = ring.contains { !now.isReady($0) }
        }
        let keep = Set(TileKey.covering(visible.grown(side * 2), pixels: now.pixels))
        for (key, tile) in now.tiles where !keep.contains(key) {
            spare += tile.textures
            now.tiles[key] = nil
        }
        if spare.count > wanted.count { spare.removeLast(spare.count - wanted.count) }
        return missing || more
    }

    private func isComplete(_ level: Level, _ visible: Box) -> Bool {
        TileKey.covering(visible, pixels: level.pixels).allSatisfy(level.isReady)
    }

    /// 把一块补到最新：没有就从头画，有就只画新添的几笔。最多画 most 笔，返回画了几笔。
    private func paint(_ key: TileKey, _ level: inout Level, _ most: Int, _ commands: MTLCommandBuffer) throws -> Int {
        if let tile = level.tiles[key], tile.drawn == strokes.count { return 0 }
        let side = Double(TileKey.size), size = SIMD2<Float>(repeating: Float(side))
        let area = key.box(pixels: level.pixels)
        let origin = Point(-Double(key.x) * side, -Double(key.y) * side)
        let old = level.tiles[key]
        let texture = try old?.texture ?? spare.popLast() ?? gpu.texture(TileKey.size, TileKey.size)
        // 多留一个像素：边缘的抗锯齿会超出包围盒
        var fresh: [Placed] = [], next = old?.drawn ?? 0
        while next < strokes.count, fresh.count < most {
            if strokes[next].shape.box.grown(1 / level.pixels).meets(area) { fresh.append(strokes[next]) }
            next += 1
        }
        var tile = Tile(texture: texture, shine: old?.shine, drawn: next, ready: old?.ready == true || next == strokes.count)
        defer { level.tiles[key] = tile }
        if old != nil && fresh.isEmpty { return 0 }
        painted += 1

        // 荧光笔往回折得多，层数超过四就分几份，一份接一份地画
        var parts: [(stroke: Placed, layers: Range<Int>, box: Box)] = []
        for stroke in fresh {
            let whole = stroke.pixels(scale: level.pixels, origin: origin)
            let box = Box(min: pointwiseMax(whole.min, Point(0, 0)), max: pointwiseMin(whole.max, Point(side, side)))
            guard box.width > 0, box.height > 0 else { continue }
            for part in stroke.parts { parts.append((stroke, part, box)) }
        }
        let slots = Passes.plan(parts.map { Item(Cells($0.box, in: Point(side, side)), channels: $0.layers.count, reads: $0.stroke.highlights) })
        let coverage = try self.coverage ?? gpu.texture(TileKey.size, TileKey.size, .rgba16Float)
        self.coverage = coverage
        var clear: MTLClearColor? = old == nil ? .some(.none) : nil
        func wipe(_ texture: MTLTexture, _ color: MTLClearColor) {
            commands.makeRenderCommandEncoder(descriptor: gpu.pass(texture, clear: color))?.endEncoding()
        }
        if slots.isEmpty, let color = clear { wipe(texture, color) }
        for pass in 0..<((slots.map(\.pass).max() ?? -1) + 1) {
            let mine = slots.indices.filter { slots[$0].pass == pass }
            guard let adding = commands.makeRenderCommandEncoder(descriptor: gpu.pass(coverage, clear: .some(.none))) else { return fresh.count }
            adding.setRenderPipelineState(gpu.edges)
            for i in mine {
                parts[i].stroke.accumulate(adding, parts[i].layers, slots[i].channels, scale: level.pixels, origin: origin, size: size)
            }
            adding.endEncoding()

            let marks = mine.filter { parts[$0].stroke.highlights }.map { parts[$0].box }
            if let first = marks.first {
                if let color = clear { wipe(texture, color) }
                clear = nil
                if tile.shine == nil {
                    let made = try spare.popLast() ?? gpu.texture(TileKey.size, TileKey.size)
                    wipe(made, .white)
                    tile.shine = made
                }
                let under = try self.under ?? (gpu.texture(TileKey.size, TileKey.size), gpu.texture(TileKey.size, TileKey.size))
                self.under = under
                guard let copying = commands.makeBlitCommandEncoder() else { return fresh.count }
                let part = marks.dropFirst().reduce(first) { $0.joined($1) }
                for (from, to) in [(texture, under.ink), (tile.shine!, under.shine)] { copying.copy(from, to, part) }
                copying.endEncoding()
            }
            let beside = marks.isEmpty ? nil : tile.shine
            guard let colouring = commands.makeRenderCommandEncoder(descriptor: gpu.pass(texture, clear: clear, beside: beside)) else { return fresh.count }
            clear = nil
            let quads = Quads(gpu: gpu, encoder: colouring, size: size)
            for i in mine {
                let args = parts[i].stroke.paint(parts[i].box, slots[i].channels, size: size)
                if parts[i].stroke.highlights, let under = under {
                    quads.draw(gpu.highlight, args, coverage, under.ink, under.shine)
                } else {
                    quads.draw(beside == nil ? gpu.cover : gpu.coverBeside, args, coverage)
                }
            }
            colouring.endEncoding()
        }
        return fresh.count
    }

    /// 看得见的地方有没有荧光笔：有的话，贴之前要先把底色画好。
    func highlights(_ visible: Box) -> Bool {
        var found = false
        eachTile(visible) { tile, _, _, _ in found = found || tile.shine != nil }
        return found
    }

    /// 贴到目标上。origin 是世界原点在目标里的像素位置，pixels 是现在的比例。
    /// under 是已经画好的底色：先按荧光笔改它，再贴笔迹。
    func draw(_ quads: Quads, _ visible: Box, pixels: Double, origin: Point, under: MTLTexture?) {
        eachTile(visible) { tile, key, level, part in
            let whole = key.box(pixels: level.pixels)
            var shown = whole
            if let part = part {
                shown = Box(min: pointwiseMax(whole.min, part.min), max: pointwiseMin(whole.max, part.max))
                guard shown.width > 0, shown.height > 0 else { return }
            }
            let place = Box(min: shown.min * pixels + origin, max: shown.max * pixels + origin)
            let cut = Box(min: (shown.min - whole.min) / whole.width, max: (shown.max - whole.min) / whole.width)
            let exact = level.pixels == pixels
            if let shine = tile.shine, let under = under {
                quads.draw(gpu.shine, QuadArgs(box: place.floats, from: cut.floats, size: quads.size), shine, under, sampler: exact ? gpu.nearest : gpu.linear)
            }
            quads.image(tile.texture, place, part: cut, exact: exact)
        }
    }

    /// 现在这套里有的块；还没画的，用旧的那套里盖着它的几块顶上，只贴缺的那一片（最后一个参数）。
    private func eachTile(_ visible: Box, _ body: (Tile, TileKey, Level, Box?) -> Void) {
        guard let level = level else { return }
        for key in TileKey.covering(visible, pixels: level.pixels) {
            if let tile = level.tiles[key], tile.ready {
                body(tile, key, level, nil)
            } else if let before = before {
                let hole = key.box(pixels: level.pixels)
                for old in TileKey.covering(hole, pixels: before.pixels) {
                    if let tile = before.tiles[old], tile.ready { body(tile, old, before, hole) }
                }
            }
        }
    }
}

extension MTLBlitCommandEncoder {
    /// 两张一样大的贴图，拷同一个位置的一块。
    func copy(_ from: MTLTexture, _ to: MTLTexture, _ part: Box) {
        let origin = MTLOrigin(x: Int(part.min.x), y: Int(part.min.y), z: 0)
        copy(from: from, sourceSlice: 0, sourceLevel: 0, sourceOrigin: origin,
             sourceSize: MTLSize(width: Int(part.width), height: Int(part.height), depth: 1),
             to: to, destinationSlice: 0, destinationLevel: 0, destinationOrigin: origin)
    }
}

/// 正在写的那一笔：每帧整笔重算、重画，只画它的包围盒那么大。
final class LiveInk {
    let gpu: GPU
    private var coverage: MTLTexture?
    /// 荧光笔几层乘起来，底下的颜色还剩多少
    private var left: MTLTexture?
    private var placed: Placed?
    private var box = Box(0, 0, 0, 0)

    init(_ gpu: GPU) { self.gpu = gpu }

    /// 要读底下的颜色：底下的得先画到别的地方。
    var highlights: Bool { placed?.highlights == true }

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
        let area = SIMD2<Float>(Float(width), Float(height))
        func fit(_ texture: MTLTexture?, _ format: MTLPixelFormat) throws -> MTLTexture {
            if let texture = texture, texture.width == width, texture.height == height, texture.pixelFormat == format { return texture }
            return try gpu.texture(width, height, format)
        }
        let coverage = try fit(self.coverage, made.highlights ? .rgba16Float : .r16Float)
        self.coverage = coverage
        let left = made.highlights ? try fit(self.left, .r16Float) : nil
        self.left = left
        for (i, part) in made.parts.enumerated() {
            let channels = Array(0..<part.count)
            guard let adding = commands.makeRenderCommandEncoder(descriptor: gpu.pass(coverage, clear: .some(.none))) else { return }
            adding.setRenderPipelineState(made.highlights ? gpu.edges : gpu.edgesAlone)
            made.accumulate(adding, part, channels, scale: pixels, origin: origin - box.min, size: area)
            adding.endEncoding()
            guard let left = left else { continue }
            guard let multiplying = commands.makeRenderCommandEncoder(descriptor: gpu.pass(left, clear: i == 0 ? .some(.white) : nil)) else { return }
            Quads(gpu: gpu, encoder: multiplying, size: area)
                .draw(gpu.left, made.paint(Box(0, 0, box.width, box.height), channels, size: area), coverage)
            multiplying.endEncoding()
        }
        placed = made
    }

    /// under 是画好的底下，只有荧光笔要。
    func draw(_ quads: Quads, under: MTLTexture?) {
        guard let placed = placed, let coverage = coverage else { return }
        let args = placed.paint(box, [0], size: quads.size, at: box.min)
        if placed.highlights {
            guard let left = left, let under = under else { return }
            quads.draw(gpu.darken, args, left, under)
        } else {
            quads.draw(gpu.cover, args, coverage)
        }
    }
}
