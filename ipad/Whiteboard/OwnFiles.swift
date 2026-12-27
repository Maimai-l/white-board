import CoreGraphics
import CryptoKit
import Foundation
import ImageIO
import PDFKit

/// iPad 自己收下导入的文件、画给页面看：同步内核不认识 PDF 和图片，只管它们归哪块白板（kernel/src/host/files.rs）。
///
/// 规矩和 Mac 一样（whiteboard/docs.py、picturefiles.py、pictureworker.py），文件也放在同名的目录里：文档板的原件是
/// ``docs/<白板><扩展名>``，图片是 ``docs/picture-<内容的摘要><扩展名>``，等着选页的在 ``incoming/``。
///
/// 只用 Mac 和 iPad 都有的库：用例在 Mac 上直接跑（ipad/Tests/main.swift）。
struct OwnFiles {
    /// 用不了的文件，和存不下、读不出不是一回事：页面不会再传一次
    struct Refused: Error { let why: String }
    /// 只到了一半：再传一次就好
    struct Incomplete: Error {}

    struct Look: Equatable {
        let type: String
        let ext: String
        /// 每页的宽、高：PDF 是 pt，图片是像素
        let pages: [[Double]]
        let total: Int
    }

    struct Picture: Equatable {
        let src: String
        let width: Int
        let height: Int
    }

    /// 导入时最多给这么多页选（models.MAX_SOURCE_PAGES）
    private static let mostPages = 5000
    // 和 pictureworker.py、picturefiles.py 的同名常数一样
    private static let maxSide = 50_000
    private static let maxPixels = 120_000_000
    private static let maxPictureBytes = 64 << 20
    private static let maxLosslessBytes = 4_000_000
    private static let views = 64...4096
    private static let maxViewSide = 16_384.0

    /// 系统叫它什么、扩展名写什么
    private static let kinds = [
        "public.jpeg": ".jpg", "public.png": ".png", "com.compuserve.gif": ".gif", "org.webmproject.webp": ".webp",
        "com.microsoft.bmp": ".bmp", "public.tiff": ".tif",
    ]

    let docs: URL
    let incoming: URL

    init(folder: URL) {
        docs = folder.appendingPathComponent("docs")
        incoming = folder.appendingPathComponent("incoming")
    }

    // MARK: - 文档板的原件

    /// 收下要做成文档板的文件，写成 ``incoming/<id><扩展名>``，说出有哪些页。
    func take(_ data: Data, as id: String) throws -> Look {
        if data.prefix(1024).range(of: Data("%PDF-".utf8)) != nil {
            let file = incoming.appendingPathComponent(id + ".pdf")
            try data.write(to: file, options: .atomic)
            do {
                return try OwnFiles.look(at: file)
            } catch {
                try? FileManager.default.removeItem(at: file)
                throw error
            }
        }
        let image = try Image(data)
        // 手机照片常常横着存，另记一个方向：转正了再存，画页面、导出都不用再管
        let (body, ext) = image.turned || image.ext == nil ? try image.upright() : (data, image.ext!)
        try body.write(to: incoming.appendingPathComponent(id + ext), options: .atomic)
        return Look(type: "image", ext: ext, pages: [[Double(image.width), Double(image.height)]], total: 1)
    }

    private static func look(at file: URL) throws -> Look {
        guard let document = PDFDocument(url: file), !document.isLocked, document.pageCount > 0 else {
            throw Refused(why: "PDF 打不开，可能已加密或损坏")
        }
        let pages = try (0..<min(document.pageCount, mostPages)).map { index -> [Double] in
            try autoreleasepool {
                guard let page = document.page(at: index) else { throw Refused(why: "PDF 第 \(index + 1) 页读不出来") }
                let size = PageDrawing.size(of: page)
                guard size.width > 0, size.height > 0, size.width < 1e6, size.height < 1e6 else {
                    throw Refused(why: "PDF 第 \(index + 1) 页的大小不对")
                }
                return [Double(size.width), Double(size.height)]
            }
        }
        return Look(type: "pdf", ext: ".pdf", pages: pages, total: document.pageCount)
    }

    /// 白板的原件，或者等着选页的那一份。
    func original(_ id: String, staged: Bool = false) -> URL? {
        find(id, in: staged ? incoming : docs, [".pdf"] + OwnFiles.kinds.values)
    }

    private func find(_ name: String, in folder: URL, _ endings: [String]) -> URL? {
        endings.map { folder.appendingPathComponent(name + $0) }.first { FileManager.default.fileExists(atPath: $0.path) }
    }

    // MARK: - 贴上去的图片

    /// 收下一张图片。``named`` 是页面算的名字，对不上就是没传完整。
    func takePicture(_ data: Data, named: String) throws -> Picture {
        guard !data.isEmpty else { throw Refused(why: "图片文件为空") }
        guard data.count <= OwnFiles.maxPictureBytes else { throw Refused(why: "图片超过 64 MB") }
        guard named.isEmpty || named == OwnFiles.name(of: data) else { throw Incomplete() }
        let image = try Image(data)
        guard image.whole else { throw Refused(why: "无法打开这张图片") }
        let (body, ext) = try image.ext.map { (data, $0) } ?? image.upright()
        let src = OwnFiles.name(of: body)
        if picture(src) == nil {
            try body.write(to: docs.appendingPathComponent("picture-" + src + ext), options: .atomic)
        }
        return Picture(src: src, width: image.width, height: image.height)
    }

    /// 名字不是四十个十六进制字符的一律没有：它会拼进路径。
    func picture(_ src: String) -> URL? {
        guard src.count == 40, src.allSatisfy({ "0123456789abcdef".contains($0) }) else { return nil }
        return find("picture-" + src, in: docs, Array(OwnFiles.kinds.values))
    }

    /// 给屏幕用的一份，尺码最多 ``span``：转正，动图只有第一帧，不比原图大（pictureworker.picture_view）。
    static func view(of file: URL, span: Int) throws -> (data: Data, type: String) {
        let image = try Image(try Data(contentsOf: file, options: .mappedIfSafe))
        let span = Double(min(max(span, views.lowerBound), views.upperBound))
        let (width, height) = (Double(image.width), Double(image.height))
        let own = min(max(width, height), (width * height / 0.75).squareRoot())
        let scale = min(1, span / own, maxViewSide / max(width, height))
        let drawn = try image.drawn(longest: max(1, Int((max(width, height) * scale).rounded())))
        if image.ext != ".jpg" {
            let data = try encoded(drawn, "public.png")
            if image.seeThrough || data.count <= maxLosslessBytes { return (data, "image/png") }
        }
        return (try encoded(drawn, "public.jpeg"), "image/jpeg")
    }

    /// 名字是内容的摘要，页面（picture-upload.js）和 Mac 也这样算。
    static func name(of data: Data) -> String {
        String(SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined().prefix(40))
    }

    private static func encoded(_ image: CGImage, _ type: String) throws -> Data {
        let data = NSMutableData()
        let how = [kCGImageDestinationLossyCompressionQuality: 0.92] as CFDictionary
        guard let writer = CGImageDestinationCreateWithData(data, type as CFString, 1, nil) else {
            throw Refused(why: "无法打开这张图片")
        }
        CGImageDestinationAddImage(writer, image, how)
        guard CGImageDestinationFinalize(writer) else { throw Refused(why: "无法打开这张图片") }
        return data as Data
    }

    /// 一张图片，先只读文件头：太大的不解码。
    private struct Image {
        let source: CGImageSource
        /// 能原样存的格式的扩展名；要换成 JPEG 的（HEIC）是 nil
        let ext: String?
        /// 转正之后的
        let width: Int
        let height: Int
        let turned: Bool
        let seeThrough: Bool

        init(_ data: Data) throws {
            let heic = ["public.heic", "public.heif", "public.heics", "public.heifs"]
            guard let source = CGImageSourceCreateWithData(data as CFData, nil), CGImageSourceGetCount(source) > 0,
                  let type = CGImageSourceGetType(source) as String?, kinds[type] != nil || heic.contains(type)
            else { throw Refused(why: "不支持这种图片") }
            guard let about = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
                  let across = about[kCGImagePropertyPixelWidth] as? Int, let down = about[kCGImagePropertyPixelHeight] as? Int,
                  across > 0, down > 0
            else { throw Refused(why: "无法打开这张图片") }
            guard max(across, down) <= maxSide else { throw Refused(why: "图片的边长超过 \(maxSide) 像素") }
            guard across * down <= maxPixels else { throw Refused(why: "图片超过 \(maxPixels / 10_000) 万像素") }
            let turn = about[kCGImagePropertyOrientation] as? Int ?? 1
            self.source = source
            ext = kinds[type]
            (width, height) = (5...8).contains(turn) ? (down, across) : (across, down)
            turned = (2...8).contains(turn)
            seeThrough = about[kCGImagePropertyHasAlpha] as? Bool ?? false
        }

        /// 整张解得开，没有断在半路。
        var whole: Bool {
            guard let image = CGImageSourceCreateImageAtIndex(source, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
            else { return false }
            return image.width > 0 && CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete
        }

        func drawn(longest: Int) throws -> CGImage {
            let how: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: longest,
            ]
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, how as CFDictionary) else {
                throw Refused(why: "无法打开这张图片")
            }
            return image
        }

        /// 转正了重新存一份：有透明的存 PNG，别的存 JPEG。
        func upright() throws -> (Data, String) {
            let image = try drawn(longest: max(width, height))
            return seeThrough ? (try encoded(image, "public.png"), ".png") : (try encoded(image, "public.jpeg"), ".jpg")
        }
    }
}
