import CoreGraphics
import Foundation
import ImageIO
import PDFKit

/// Mac 不在时自己画文档板的一页（原件存在 ``Originals``）。样子要和 Mac 画的一样：同一个显示框（CropBox）、转好方向、
/// 批注和表单里填的内容都在、白底（whiteboard/docworker.py 的 ``shown_page``）。
///
/// 只用 Mac 和 iPad 都有的库：用例在 Mac 上直接跑（ipad/Tests/main.swift）。
enum PageDrawing {
    /// 和 Mac 一样的范围（docs.py 的 ``MIN_RENDER_WIDTH``、``MAX_RENDER_WIDTH``）
    static let widths = 160...2600
    /// 特别长的一页不按原宽画：解码后几百 MB，网页进程会被系统收走
    private static let mostPixels = 40_000_000.0

    /// ``file`` 的第 ``index`` 页（从 0 数），``width`` 像素宽的 JPEG。画不出来是 nil。
    static func jpeg(of file: URL, page index: Int, width: Int) -> Data? {
        let width = min(max(width, widths.lowerBound), widths.upperBound)
        guard let image = isPDF(file) ? page(of: file, index, width) : picture(file, width) else { return nil }
        let data = NSMutableData()
        guard let writer = CGImageDestinationCreateWithData(data, "public.jpeg" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(writer, image, [kCGImageDestinationLossyCompressionQuality: 0.85] as CFDictionary)
        return CGImageDestinationFinalize(writer) ? data as Data : nil
    }

    static func isPDF(_ file: URL) -> Bool {
        guard let handle = try? FileHandle(forReadingFrom: file) else { return false }
        defer { try? handle.close() }
        // 有的 PDF 前面多几个字节
        return handle.readData(ofLength: 1024).range(of: Data("%PDF-".utf8)) != nil
    }

    private static func page(of file: URL, _ index: Int, _ width: Int) -> CGImage? {
        guard let document = PDFDocument(url: file), index >= 0, index < document.pageCount,
              let page = document.page(at: index)
        else { return nil }
        return paint(size(of: page), width) { page.draw(with: .cropBox, to: $0) }
    }

    /// 转好方向的一页多大，单位 pt。
    static func size(of page: PDFPage) -> CGSize {
        let box = page.bounds(for: .cropBox)
        return page.rotation % 180 != 0 ? CGSize(width: box.height, height: box.width) : box.size
    }

    /// 图片做的文档板只有一页。
    private static func picture(_ file: URL, _ width: Int) -> CGImage? {
        guard let image = photo(file) else { return nil }
        let size = CGSize(width: image.width, height: image.height)
        return paint(size, width) { $0.draw(image, in: CGRect(origin: .zero, size: size)) }
    }

    static func photo(_ file: URL) -> CGImage? {
        CGImageSourceCreateWithURL(file as CFURL, nil).flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
    }

    /// 白底上按 ``size`` 的坐标画，得到 ``width`` 像素宽的图。
    private static func paint(_ size: CGSize, _ width: Int, _ draw: (CGContext) -> Void) -> CGImage? {
        guard size.width > 0, size.height > 0 else { return nil }
        let full = Double(width) * Double(width) * Double(size.height / size.width)
        let across = full > mostPixels ? Double(width) * (mostPixels / full).squareRoot() : Double(width)
        let pixels = (wide: max(1, Int(across.rounded())), high: max(1, Int((across * Double(size.height / size.width)).rounded())))
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                  data: nil, width: pixels.wide, height: pixels.high, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
              )
        else { return nil }
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: pixels.wide, height: pixels.high))
        context.interpolationQuality = .high
        context.scaleBy(x: CGFloat(pixels.wide) / size.width, y: CGFloat(pixels.high) / size.height)
        draw(context)
        return context.makeImage()
    }
}
