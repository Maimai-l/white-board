import CanvasCore
import CoreGraphics
import Foundation
import Metal

/// 一份打开的 PDF：在别的线程里画页图，画好交给主线程。
///
/// 用 CGPDFDocument 画，不画批注和表单里填的内容（PDFKit 才画）：原型只比翻页，够用。
public final class Document {
    public let pages: Pages
    /// 有新的页图时在主线程上调用
    public var onImage: (() -> Void)?

    private let gpu: GPU
    private let data: CGDataProvider
    private let queue = DispatchQueue(label: "page images", qos: .userInitiated, attributes: .concurrent)
    /// 每个线程用自己的一份：同一个 CGPDFDocument 不能同时在两个线程里画
    private var idle: [CGPDFDocument]
    private var wanted: [PageImage] = []
    private var running: Set<PageImage> = []
    private var failed: Set<PageImage> = []
    private(set) var ready: [PageImage: MTLTexture] = [:]
    /// 画一张清楚的整页花多久，最近一次，秒
    public private(set) var lastRender = 0.0

    static let workers = 2

    public init(_ url: URL, gpu: GPU) throws {
        let name = url.lastPathComponent
        // 整个读进内存：从「文件」里打开的原件之后可能读不到了
        guard let data = CGDataProvider(data: try Data(contentsOf: url) as CFData) else { throw GPUError(description: "\(name) 读不出来") }
        idle = (0..<Document.workers).compactMap { _ in CGPDFDocument(data) }
        guard let first = idle.first, idle.count == Document.workers else { throw GPUError(description: "\(name) 不是 PDF") }
        for document in idle where document.isEncrypted && !document.isUnlocked {
            guard document.unlockWithPassword("") else { throw GPUError(description: "\(name) 要密码") }
        }
        let sizes = (0..<first.numberOfPages).map { first.page(at: $0 + 1).map(Document.size) ?? Point(595, 842) }
        guard let pages = Pages(sizes) else { throw GPUError(description: "\(name) 里没有页") }
        (self.pages, self.gpu, self.data) = (pages, gpu, data)
    }

    /// 转正之后的大小。
    static func size(_ page: CGPDFPage) -> Point {
        let box = page.getBoxRect(.cropBox)
        let sideways = page.rotationAngle % 180 != 0
        return sideways ? Point(Double(box.height), Double(box.width)) : Point(Double(box.width), Double(box.height))
    }

    /// 告诉它现在要哪些页图。不再要的扔掉，还没开始画的不画了。
    func want(_ images: [PageImage]) {
        guard images != wanted else { return }
        wanted = images
        let keep = Set(images)
        // 眼前这一页换新的比例时，旧的留到新的画好
        let done = Set(images.filter { ready[$0] != nil && $0.kind == .whole }.map(\.page))
        let showing = Set(images.filter { $0.kind == .whole }.map(\.page))
        let moving = showing.isEmpty
        let near = Set(images.map(\.page))
        for image in ready.keys where !keep.contains(image) {
            let stale = image.kind == .small || done.contains(image.page) || !(moving ? near : showing).contains(image.page)
            if stale { ready[image] = nil }
        }
        start()
    }

    public var isBusy: Bool { !running.isEmpty }

    /// 要的都画好了：测试和截图用它知道什么时候不会再变。
    public var isSettled: Bool { wanted.allSatisfy { ready[$0] != nil || failed.contains($0) } }

    private func start() {
        while let document = idle.last, let next = wanted.first(where: { ready[$0] == nil && !running.contains($0) && !failed.contains($0) }) {
            idle.removeLast()
            running.insert(next)
            queue.async { [gpu] in
                let began = DispatchTime.now().uptimeNanoseconds
                let result = Result { try Document.draw(next, from: document, gpu) }
                let took = Double(DispatchTime.now().uptimeNanoseconds - began) / 1e9
                DispatchQueue.main.async { [weak self] in
                    guard let self = self else { return }
                    self.idle.append(document)
                    self.running.remove(next)
                    switch result {
                    case .success(let texture):
                        // 画的时候已经翻走了，就不要了
                        if self.wanted.contains(next) {
                            self.ready[next] = texture
                            if next.kind == .whole {
                                for old in self.ready.keys where old.page == next.page && old.kind == .whole && old != next { self.ready[old] = nil }
                                self.lastRender = took
                            }
                            if next.kind == .part {
                                for old in self.ready.keys where old.page == next.page && old.kind == .part && old != next { self.ready[old] = nil }
                            }
                        }
                    case .failure(let error):
                        self.failed.insert(next)
                        NSLog("Document 第 %d 页画不出来：%@", next.page + 1, String(describing: error))
                    }
                    self.start()
                    self.onImage?()
                }
            }
        }
    }

    static func draw(_ image: PageImage, from document: CGPDFDocument, _ gpu: GPU) throws -> MTLTexture {
        guard let page = document.page(at: image.page + 1) else { throw GPUError(description: "没有这一页") }
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue),
              let bytes = context.data
        else { throw GPUError(description: "内存不够") }
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let size = Document.size(page)
        // 图片的左上角在页里的 (x, y)；CGContext 的原点在左下
        let height = (size.y * image.pixels).rounded()
        context.translateBy(x: CGFloat(-image.x), y: CGFloat(Double(image.y + image.height) - height))
        context.scaleBy(x: CGFloat(image.pixels), y: CGFloat(image.pixels))
        context.concatenate(page.getDrawingTransform(.cropBox, rect: CGRect(x: 0, y: 0, width: size.x, height: size.y), rotate: 0, preserveAspectRatio: true))
        context.clip(to: page.getBoxRect(.cropBox))
        context.interpolationQuality = .high
        context.drawPDFPage(page)
        let texture = try gpu.texture(image.width, image.height, readable: true)
        texture.replace(region: MTLRegionMake2D(0, 0, image.width, image.height), mipmapLevel: 0, withBytes: bytes, bytesPerRow: context.bytesPerRow)
        return texture
    }

    public var bytes: Int { ready.keys.reduce(0) { $0 + $1.bytes } }
    public var count: Int { ready.count }

    /// 这一页有图了，不管清不清楚。
    public func hasImage(_ page: Int) -> Bool { ready.keys.contains { $0.page == page } }

    /// 看得见的页都有清楚的图了。
    public func isSharp(_ visible: Box, pixels: Double) -> Bool {
        pages.visible(visible).allSatisfy { page in
            ready.keys.contains { $0.page == page && $0.kind != .small && abs($0.pixels - pixels) < 1e-9 }
        }
    }
}
