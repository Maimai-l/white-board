/// 一格 16×16 的占用图：一笔在小块里占了哪些格子。只会多算，不会漏。
public struct Cells: Equatable {
    var bits = SIMD4<UInt64>(repeating: 0)

    /// box 和 size 是同一种单位，box 相对于小块的左上角。
    public init(_ box: Box, in size: Point) {
        func cell(_ v: Double, _ whole: Double) -> Int { min(15, max(0, Int(v / whole * 16))) }
        let x0 = cell(box.min.x, size.x), x1 = cell(box.max.x, size.x)
        let y0 = cell(box.min.y, size.y), y1 = cell(box.max.y, size.y)
        let row = UInt64((1 << (x1 + 1)) - (1 << x0))
        for y in y0...y1 { bits[y / 4] |= row << UInt64(y % 4 * 16) }
    }

    init() {}
    func meets(_ other: Cells) -> Bool { bits & other.bits != SIMD4(repeating: 0) }
    mutating func add(_ other: Cells) { bits |= other.bits }
}

/// 一笔排在第几遍、用覆盖率图的哪个通道。
public struct Slot: Equatable {
    public var pass: Int
    public var channel: Int
}

/// 一遍里能一起画哪些笔。
///
/// 每一笔要先把覆盖率加进一张图，再按它上色。覆盖率图有四个通道：碰不到的几笔可以用同一个通道，
/// 碰得到的用不同的通道，四个都占了就换下一遍。上色按原来的先后，所以叠在一起的顺序不变。
public enum Passes {
    public static func plan(_ strokes: [Cells]) -> [Slot] {
        var used: [[Cells]] = []
        return strokes.map { cells in
            // 最后一遍有碰得到的笔，就不能排到它前面去
            var pass = used.lastIndex { channels in channels.contains { $0.meets(cells) } } ?? 0
            if pass < used.count, let free = used[pass].firstIndex(where: { !$0.meets(cells) }) {
                used[pass][free].add(cells)
                return Slot(pass: pass, channel: free)
            }
            if pass < used.count { pass += 1 }
            if pass == used.count { used.append(Array(repeating: Cells(), count: 4)) }
            used[pass][0].add(cells)
            return Slot(pass: pass, channel: 0)
        }
    }
}

/// 笔迹缓存的一块：固定 512 像素见方，按画它时的比例算位置。
public struct TileKey: Hashable {
    public static let size = 512
    public var x: Int
    public var y: Int

    public init(_ x: Int, _ y: Int) {
        self.x = x
        self.y = y
    }

    /// 比例是「像素 ÷ 世界单位」时，这个范围要哪些块。
    public static func covering(_ box: Box, pixels scale: Double) -> [TileKey] {
        let side = Double(size)
        func at(_ v: Double) -> Int { Int((v * scale / side).rounded(.down)) }
        let x0 = at(box.min.x), x1 = at(box.max.x), y0 = at(box.min.y), y1 = at(box.max.y)
        return (y0...y1).flatMap { y in (x0...x1).map { TileKey($0, y) } }
    }

    /// 这一块盖住的世界范围。
    public func box(pixels scale: Double) -> Box {
        let side = Double(TileKey.size) / scale
        return Box(Double(x) * side, Double(y) * side, side, side)
    }
}
