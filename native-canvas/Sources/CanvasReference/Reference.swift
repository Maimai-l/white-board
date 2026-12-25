import CanvasCore
import CanvasRender
import CoreGraphics
import Foundation
import ImageIO
import Metal

/// 一张图，每像素 B G R A 四个字节。
public struct Bitmap: Equatable {
    public var width: Int
    public var height: Int
    public var bytes: [UInt8]

    /// (x, y) 处的 [红, 绿, 蓝]
    public func at(_ x: Int, _ y: Int) -> [Int] {
        let i = (y * width + x) * 4
        return [Int(bytes[i + 2]), Int(bytes[i + 1]), Int(bytes[i])]
    }

    /// 两张图每个通道的差：最大多少、平均多少、差得明显（超过 24）的有几个像素
    public func difference(_ other: Bitmap) -> (most: Int, mean: Double, far: Int) {
        precondition(width == other.width && height == other.height)
        var most = 0, sum = 0, far = 0
        for i in stride(from: 0, to: bytes.count, by: 4) {
            var worst = 0
            for c in 0..<3 {
                let d = abs(Int(bytes[i + c]) - Int(other.bytes[i + c]))
                worst = max(worst, d)
                sum += d
            }
            most = max(most, worst)
            if worst > 24 { far += 1 }
        }
        return (most, Double(sum) / Double(width * height * 3), far)
    }

    public func write(to url: URL) throws {
        var copy = bytes
        let image = copy.withUnsafeMutableBytes { Reference.context(width, height, $0.baseAddress)?.makeImage() }
        guard let image = image, let out = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            throw CocoaError(.fileWriteUnknown)
        }
        CGImageDestinationAddImage(out, image, nil)
        guard CGImageDestinationFinalize(out) else { throw CocoaError(.fileWriteUnknown) }
    }
}

/// 处理器画的标准答案，和离屏画一帧。
public enum Reference {
    static func context(_ width: Int, _ height: Int, _ data: UnsafeMutableRawPointer?) -> CGContext? {
        CGContext(data: data, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                  space: CGColorSpace(name: CGColorSpace.sRGB)!,
                  bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
    }

    /// 网页画一笔用的路径，每一层一条（stroke.js 的 strokePaths）。
    static func paths(_ stroke: Stroke) -> [CGPath] {
        func cg(_ q: Point) -> CGPoint { CGPoint(x: q.x, y: q.y) }
        return stroke.outlines().map { layer in
            let path = CGMutablePath()
            for p in layer where stroke.tool == .highlighter {
                path.addLines(between: p.map(cg))
                path.closeSubpath()
            }
            for p in layer where stroke.tool != .highlighter && p.count >= 4 {
                path.move(to: cg(p[0]))
                for i in 1..<(p.count - 1) { path.addQuadCurve(to: cg((p[i] + p[i + 1]) / 2), control: cg(p[i])) }
                path.closeSubpath()
            }
            return path
        }
    }

    /// 用 CoreGraphics 在白底上画，每个像素先按 fine × fine 个小格画再平均。
    /// 荧光笔用网页画布上同名的混色 darken。
    public static func draw(_ strokes: [Stroke], width: Int, height: Int, pixels: Double, origin: Point, fine: Int = 1) -> Bitmap {
        var big = [UInt8](repeating: 255, count: width * height * fine * fine * 4)
        big.withUnsafeMutableBytes { raw in
            guard let c = context(width * fine, height * fine, raw.baseAddress) else { fatalError("内存不够") }
            c.translateBy(x: 0, y: CGFloat(height * fine))
            c.scaleBy(x: CGFloat(fine), y: CGFloat(-fine))
            c.translateBy(x: CGFloat(origin.x), y: CGFloat(origin.y))
            c.scaleBy(x: CGFloat(pixels), y: CGFloat(pixels))
            for stroke in strokes {
                c.setBlendMode(stroke.tool == .highlighter ? .darken : .normal)
                c.setFillColor(CGColor(srgbRed: CGFloat(stroke.color >> 16 & 255) / 255, green: CGFloat(stroke.color >> 8 & 255) / 255,
                                       blue: CGFloat(stroke.color & 255) / 255, alpha: CGFloat(stroke.alpha)))
                for path in paths(stroke) {
                    c.addPath(path)
                    c.fillPath(using: .winding)
                }
            }
        }
        if fine == 1 { return Bitmap(width: width, height: height, bytes: big) }
        var out = [UInt8](repeating: 255, count: width * height * 4)
        for y in 0..<height {
            for x in 0..<width {
                for c in 0..<4 {
                    var sum = 0
                    for dy in 0..<fine {
                        for dx in 0..<fine { sum += Int(big[((y * fine + dy) * width * fine + x * fine + dx) * 4 + c]) }
                    }
                    out[(y * width + x) * 4 + c] = UInt8((sum + fine * fine / 2) / (fine * fine))
                }
            }
        }
        return Bitmap(width: width, height: height, bytes: out)
    }
}

/// 不上屏地画：量时间、存成图片。
public final class Offscreen {
    public let canvas: Canvas
    public let target: MTLTexture
    public let size: Point
    public let density: Double

    public init(_ canvas: Canvas, size: Point, density: Double) throws {
        (self.canvas, self.size, self.density) = (canvas, size, density)
        target = try canvas.gpu.texture(Int(size.x * density), Int(size.y * density), readable: true)
    }

    /// 画一帧，等它画完。返回主线程和显卡各花了多久（秒），和还有没有没画完的。
    @discardableResult
    public func frame(_ motion: Canvas.Motion = .still) throws -> (cpu: Double, gpu: Double, more: Bool) {
        guard let commands = canvas.gpu.queue.makeCommandBuffer() else { throw GPUError(description: "没有命令缓冲") }
        let began = DispatchTime.now().uptimeNanoseconds
        let more = try canvas.draw(into: target, size: size, density: density, motion: motion, commands)
        commands.commit()
        let cpu = Double(DispatchTime.now().uptimeNanoseconds - began) / 1e9
        commands.waitUntilCompleted()
        if let error = commands.error { throw error }
        return (cpu, commands.gpuEndTime - commands.gpuStartTime, more)
    }

    /// 画到不再变为止：笔迹的块都补齐，页图都画好。
    public func settle() throws {
        while true {
            let more = try frame().more
            if !more && canvas.document?.isSettled != false { return }
            RunLoop.main.run(mode: .default, before: Date(timeIntervalSinceNow: 0.005))
        }
    }

    public func picture() -> Bitmap {
        var out = Bitmap(width: target.width, height: target.height, bytes: [UInt8](repeating: 0, count: target.width * target.height * 4))
        target.getBytes(&out.bytes, bytesPerRow: target.width * 4, from: MTLRegionMake2D(0, 0, target.width, target.height), mipmapLevel: 0)
        return out
    }
}
