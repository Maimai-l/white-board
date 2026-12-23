import CanvasCore
import Metal
import simd

struct StrokeArgs {
    var shift: SIMD2<Float>
    var scale: Float
    var segments: Float
    var size: SIMD2<Float>
    var pad = SIMD2<Float>(0, 0)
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

        func pipeline(_ vertex: String, _ fragment: String, _ format: MTLPixelFormat, adding: Bool = false) throws -> MTLRenderPipelineState {
            let made = MTLRenderPipelineDescriptor()
            made.label = fragment
            made.vertexFunction = library.makeFunction(name: vertex)
            made.fragmentFunction = library.makeFunction(name: fragment)
            let target = made.colorAttachments[0]!
            target.pixelFormat = format
            target.isBlendingEnabled = true
            target.sourceRGBBlendFactor = .one
            target.sourceAlphaBlendFactor = .one
            target.destinationRGBBlendFactor = adding ? .one : .oneMinusSourceAlpha
            target.destinationAlphaBlendFactor = adding ? .one : .oneMinusSourceAlpha
            return try device.makeRenderPipelineState(descriptor: made)
        }
        edges = try pipeline("edgeVertex", "edgeFragment", .rgba16Float, adding: true)
        edgesAlone = try pipeline("edgeVertex", "edgeFragment", .r16Float, adding: true)
        cover = try pipeline("quadVertex", "coverFragment", GPU.format)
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
        #if targetEnvironment(simulator) || os(macOS)
        made.storageMode = readable ? .managedOrShared : .private
        #else
        made.storageMode = readable ? .shared : .private
        #endif
        guard let texture = device.makeTexture(descriptor: made) else {
            throw GPUError(description: "建不了 \(width) × \(height) 的贴图")
        }
        return texture
    }

    func pass(_ target: MTLTexture, clear: MTLClearColor?) -> MTLRenderPassDescriptor {
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = target
        pass.colorAttachments[0].loadAction = clear == nil ? .load : .clear
        pass.colorAttachments[0].storeAction = .store
        if let clear = clear { pass.colorAttachments[0].clearColor = clear }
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
}

/// 0xRRGGBB 加不透明度，换成预乘的颜色。
func premultiplied(_ color: UInt32, _ alpha: Double) -> SIMD4<Float> {
    let rgb = SIMD3<Double>(Double(color >> 16 & 255), Double(color >> 8 & 255), Double(color & 255)) / 255 * alpha
    return SIMD4<Float>(Float(rgb.x), Float(rgb.y), Float(rgb.z), Float(alpha))
}

extension Box {
    var floats: SIMD4<Float> { SIMD4<Float>(Float(min.x), Float(min.y), Float(max.x), Float(max.y)) }
}

/// 往一个目标里画长方形：底色、图片、上色。
struct Quads {
    let gpu: GPU
    let encoder: MTLRenderCommandEncoder
    let size: SIMD2<Float>

    func draw(_ pipeline: MTLRenderPipelineState, _ args: QuadArgs, _ texture: MTLTexture? = nil, sampler: MTLSamplerState? = nil) {
        var args = args
        encoder.setRenderPipelineState(pipeline)
        encoder.setVertexBytes(&args, length: MemoryLayout<QuadArgs>.stride, index: 0)
        encoder.setFragmentBytes(&args, length: MemoryLayout<QuadArgs>.stride, index: 0)
        if let texture = texture { encoder.setFragmentTexture(texture, index: 0) }
        if let sampler = sampler { encoder.setFragmentSamplerState(sampler, index: 0) }
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 6)
    }

    func fill(_ box: Box, _ color: SIMD4<Float>) { draw(gpu.fill, QuadArgs(box: box.floats, size: size, color: color)) }

    /// part 是图片里的一部分，0 到 1。
    func image(_ texture: MTLTexture, _ box: Box, part: Box = Box(0, 0, 1, 1), exact: Bool) {
        draw(gpu.image, QuadArgs(box: box.floats, from: part.floats, size: size), texture, sampler: exact ? gpu.nearest : gpu.linear)
    }
}
