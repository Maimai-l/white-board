import CanvasCore
import Metal
import simd

struct StrokeArgs {
    var shift: SIMD2<Float>
    var scale: Float
    var segments: Float
    var size: SIMD2<Float>
    /// 从第几段边画起。不用 baseInstance：A8 上没有
    var first: Float
    var pad: Float = 0
    var channel: SIMD4<Float>
}

struct QuadArgs {
    var box: SIMD4<Float>
    var from = SIMD4<Float>(0, 0, 1, 1)
    var size: SIMD2<Float>
    var origin = SIMD2<Float>(0, 0)
    var color = SIMD4<Float>(0, 0, 0, 0)
    var channel = SIMD4<Float>(0, 0, 0, 0)
}

public struct GPUError: Error, CustomStringConvertible {
    public let description: String
    public init(description: String) { self.description = description }
}

/// 设备、管线和几个画图的小动作。
public final class GPU {
    public static let format = MTLPixelFormat.bgra8Unorm

    public let device: MTLDevice
    public let queue: MTLCommandQueue
    let edges: MTLRenderPipelineState
    let edgesAlone: MTLRenderPipelineState
    let cover: MTLRenderPipelineState
    /// 和荧光笔同一遍里的钢笔：只画笔迹那张，不动 shine
    let coverBeside: MTLRenderPipelineState
    let highlight: MTLRenderPipelineState
    let shine: MTLRenderPipelineState
    let left: MTLRenderPipelineState
    let darken: MTLRenderPipelineState
    let fill: MTLRenderPipelineState
    let image: MTLRenderPipelineState
    let grid: MTLRenderPipelineState
    let shadow: MTLRenderPipelineState
    let nearest: MTLSamplerState
    let linear: MTLSamplerState

    public init(device: MTLDevice? = MTLCreateSystemDefaultDevice()) throws {
        guard let device = device, let queue = device.makeCommandQueue() else { throw GPUError(description: "没有可用的显卡") }
        self.device = device
        self.queue = queue
        let options = MTLCompileOptions()
        options.languageVersion = .version2_3
        let library = try device.makeLibrary(source: shaderSource, options: options)

        enum Blend { case over, add, multiply, replace }
        func pipeline(_ vertex: String, _ fragment: String, _ format: MTLPixelFormat, _ blend: Blend = .over, beside: MTLColorWriteMask? = nil) throws -> MTLRenderPipelineState {
            let made = MTLRenderPipelineDescriptor()
            made.label = fragment
            made.vertexFunction = library.makeFunction(name: vertex)
            made.fragmentFunction = library.makeFunction(name: fragment)
            let target = made.colorAttachments[0]!
            target.pixelFormat = format
            target.isBlendingEnabled = blend != .replace
            let source: MTLBlendFactor = blend == .multiply ? .zero : .one
            let destination: MTLBlendFactor = blend == .over ? .oneMinusSourceAlpha : blend == .add ? .one : .sourceColor
            target.sourceRGBBlendFactor = source
            target.sourceAlphaBlendFactor = source
            target.destinationRGBBlendFactor = destination
            target.destinationAlphaBlendFactor = destination
            if let mask = beside {
                made.colorAttachments[1].pixelFormat = format
                made.colorAttachments[1].writeMask = mask
            }
            return try device.makeRenderPipelineState(descriptor: made)
        }
        edges = try pipeline("edgeVertex", "edgeFragment", .rgba16Float, .add)
        edgesAlone = try pipeline("edgeVertex", "edgeFragment", .r16Float, .add)
        cover = try pipeline("quadVertex", "coverFragment", GPU.format)
        coverBeside = try pipeline("quadVertex", "coverFragment", GPU.format, beside: [])
        highlight = try pipeline("quadVertex", "highlightFragment", GPU.format, .replace, beside: .all)
        shine = try pipeline("quadVertex", "shineFragment", GPU.format, .replace)
        left = try pipeline("quadVertex", "leftFragment", .r16Float, .multiply)
        darken = try pipeline("quadVertex", "darkenFragment", GPU.format, .replace)
        fill = try pipeline("quadVertex", "fillFragment", GPU.format)
        image = try pipeline("quadVertex", "imageFragment", GPU.format)
        grid = try pipeline("quadVertex", "gridFragment", GPU.format)
        shadow = try pipeline("quadVertex", "shadowFragment", GPU.format)

        func sampler(_ filter: MTLSamplerMinMagFilter) throws -> MTLSamplerState {
            let made = MTLSamplerDescriptor()
            made.minFilter = filter
            made.magFilter = filter
            guard let state = device.makeSamplerState(descriptor: made) else { throw GPUError(description: "建不了采样器") }
            return state
        }
        nearest = try sampler(.nearest)
        linear = try sampler(.linear)
    }

    public func texture(_ width: Int, _ height: Int, _ format: MTLPixelFormat = GPU.format, readable: Bool = false) throws -> MTLTexture {
        let made = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: format, width: width, height: height, mipmapped: false)
        made.usage = [.renderTarget, .shaderRead]
        made.storageMode = readable ? .managedOrShared : .private
        guard let texture = device.makeTexture(descriptor: made) else {
            throw GPUError(description: "建不了 \(width) × \(height) 的贴图")
        }
        return texture
    }

    func pass(_ target: MTLTexture, clear: MTLClearColor?, beside: MTLTexture? = nil) -> MTLRenderPassDescriptor {
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = target
        pass.colorAttachments[0].loadAction = clear == nil ? .load : .clear
        pass.colorAttachments[0].storeAction = .store
        if let clear = clear { pass.colorAttachments[0].clearColor = clear }
        if let beside = beside {
            pass.colorAttachments[1].texture = beside
            pass.colorAttachments[1].loadAction = .load
            pass.colorAttachments[1].storeAction = .store
        }
        return pass
    }
}

extension MTLStorageMode {
    /// 处理器和显卡都读得到的：Apple 芯片上是 shared，Intel Mac 上贴图只能是 managed。
    static var managedOrShared: MTLStorageMode {
        #if os(macOS) && !arch(arm64)
        return .managed
        #else
        return .shared
        #endif
    }
}

extension MTLClearColor {
    static let none = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
    static let white = MTLClearColor(red: 1, green: 1, blue: 1, alpha: 1)
}

/// 0xRRGGBB 加不透明度，换成预乘的颜色。
func premultiplied(_ color: UInt32, _ alpha: Double) -> SIMD4<Float> {
    var out = plain(color, 1) * Float(alpha)
    out.w = Float(alpha)
    return out
}

/// 颜色和不透明度分开放，不乘。
func plain(_ color: UInt32, _ alpha: Double) -> SIMD4<Float> {
    SIMD4<Float>(Float(color >> 16 & 255) / 255, Float(color >> 8 & 255) / 255, Float(color & 255) / 255, Float(alpha))
}

extension Box {
    var floats: SIMD4<Float> { SIMD4<Float>(Float(min.x), Float(min.y), Float(max.x), Float(max.y)) }
}

/// 往一个目标里画长方形：底色、图片、上色。
struct Quads {
    let gpu: GPU
    let encoder: MTLRenderCommandEncoder
    let size: SIMD2<Float>

    func draw(_ pipeline: MTLRenderPipelineState, _ args: QuadArgs, _ textures: MTLTexture..., sampler: MTLSamplerState? = nil) {
        var args = args
        encoder.setRenderPipelineState(pipeline)
        encoder.setVertexBytes(&args, length: MemoryLayout<QuadArgs>.stride, index: 0)
        encoder.setFragmentBytes(&args, length: MemoryLayout<QuadArgs>.stride, index: 0)
        for (i, texture) in textures.enumerated() { encoder.setFragmentTexture(texture, index: i) }
        if let sampler = sampler { encoder.setFragmentSamplerState(sampler, index: 0) }
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 6)
    }

    func fill(_ box: Box, _ color: SIMD4<Float>) { draw(gpu.fill, QuadArgs(box: box.floats, size: size, color: color)) }

    /// part 是图片里的一部分，0 到 1。
    func image(_ texture: MTLTexture, _ box: Box, part: Box = Box(0, 0, 1, 1), exact: Bool) {
        draw(gpu.image, QuadArgs(box: box.floats, from: part.floats, size: size), texture, sampler: exact ? gpu.nearest : gpu.linear)
    }
}
