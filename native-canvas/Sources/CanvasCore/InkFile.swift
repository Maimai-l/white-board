import Foundation

/// 自带的对比材料，格式见 materials.py 的 ink_file。
public enum InkFile {
    public struct Broken: Error {}

    public static func read(_ data: Data) throws -> [Stroke] {
        let bytes = [UInt8](data)
        var at = 0
        func next<T: FixedWidthInteger>(_: T.Type) throws -> T {
            let size = MemoryLayout<T>.size
            guard at + size <= bytes.count else { throw Broken() }
            defer { at += size }
            return (0..<size).reduce(T(0)) { $0 | T(truncatingIfNeeded: UInt64(bytes[at + $1]) << UInt64($1 * 8)) }
        }
        func float() throws -> Double { Double(Float(bitPattern: try next(UInt32.self))) }

        let count = Int(try next(UInt32.self))
        var strokes: [Stroke] = []
        for _ in 0..<count {
            let tool = Int(try next(UInt8.self))
            guard tool < Tool.allCases.count else { throw Broken() }
            let color = try next(UInt32.self), width = try float()
            let points = try (0..<Int(try next(UInt16.self))).map { _ in InkPoint(try float(), try float(), try float()) }
            strokes.append(Stroke(points: points, tool: Tool.allCases[tool], color: color, width: width))
        }
        guard at == bytes.count else { throw Broken() }
        return strokes
    }
}
