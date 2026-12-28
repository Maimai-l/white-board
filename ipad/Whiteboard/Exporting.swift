import CoreGraphics
import CoreText
import Foundation
import ImageIO
import PDFKit

/// iPad 自己导出：把网页算好的每一页（whiteboard/web/static/js/own-export.js，格式写在它开头）画成 PDF 或 PNG。
///
/// 写在 PDF 上的，笔迹单独画一份，由内核拼到原件的页面上（kernel/src/pdf.rs），原来的文字、链接、表单域都留着。
/// 拼完核对写了字的页和屏幕上是不是一样；内容写坏的原件拼出来可能不对，那一页就连同原件整页重画。
///
/// 只用 Mac 和 iPad 都有的库：用例在 Mac 上直接跑（ipad/Tests/main.swift）。
struct Exporting {
    struct Order: Decodable {
        let board: String
        let format: String
        let pages: [Sheet]
    }

    struct Sheet: Decodable {
        let paper: [CGFloat]
        /// 缩放、左、上
        let at: [CGFloat]
        let frame: [CGFloat]
        let size: [Int]?
        let back: String?
        let source: Int?
        let draw: [Mark]
        let ink: [[Double]]
    }

    /// 笔迹、一段字或一张图片，看有哪几样。
    struct Mark: Decodable {
        let fill: String?
        let alpha: CGFloat?
        let blend: Int?
        let paths: [[Int]]?
        let not: [[Int]]?

        let text: String?
        let bold: Bool?
        let color: String?
        let x: CGFloat?
        let y: CGFloat?
        let zoom: CGFloat?
        let width: CGFloat?

        let picture: String?
        let missing: String?
        let box: [CGFloat]?
        let turn: [CGFloat]?
        let part: [CGFloat]?
    }

    enum Problem: Error {
        /// 网页给的内容不对
        case unreadable
        /// 原件不在这台 iPad 上
        case noOriginal
        case cannotDraw
    }

    /// 内核拼一份：原件、画好的笔迹、各页的说明（JSON）。
    typealias Merge = (_ original: Data, _ drawn: Data, _ pages: String) throws -> Data

    let order: Order
    private let points: [Float]
    private let original: URL?
    private let document: PDFDocument?
    private let photo: CGImage?
    private let picture: (String) -> URL?
    private let pictures = NSCache<NSString, CGImage>()

    init(_ body: Data, original: (String) -> URL?, picture: @escaping (String) -> URL?) throws {
        guard body.count >= 4 else { throw Problem.unreadable }
        let length = body.prefix(4).enumerated().reduce(0) { $0 | Int($1.element) << (8 * $1.offset) }
        guard body.count >= 4 + length, (body.count - 4 - length) % 4 == 0 else { throw Problem.unreadable }
        let start = body.startIndex + 4
        order = try JSONDecoder().decode(Order.self, from: body[start..<start + length])
        var points = [Float](repeating: 0, count: (body.count - 4 - length) / 4)
        points.withUnsafeMutableBytes { _ = body[(start + length)...].copyBytes(to: $0) }
        self.points = points
        self.picture = picture
        guard order.pages.contains(where: { $0.source != nil }) else {
            (self.original, document, photo) = (nil, nil, nil)
            return
        }
        guard let file = original(order.board) else { throw Problem.noOriginal }
        self.original = file
        if PageDrawing.isPDF(file) {
            (document, photo) = (PDFDocument(url: file), nil)
        } else {
            (document, photo) = (nil, PageDrawing.photo(file))
        }
        guard document != nil || photo != nil else { throw Problem.cannotDraw }
    }

    // MARK: - PNG

    /// 第一页画成 PNG。
    func png() throws -> Data {
        guard let sheet = order.pages.first, let size = sheet.size, size.count == 2,
              let context = Exporting.bitmap(size[0], size[1])
        else { throw Problem.unreadable }
        context.scaleBy(x: CGFloat(size[0]) / sheet.paper[0], y: CGFloat(size[1]) / sheet.paper[1])
        try paint(sheet, on: context, withSource: true)
        let data = NSMutableData()
        let dots = CGFloat(size[0]) / sheet.paper[0] * 72
        let about = [kCGImagePropertyDPIWidth: dots, kCGImagePropertyDPIHeight: dots] as CFDictionary
        guard let image = context.makeImage(),
              let writer = CGImageDestinationCreateWithData(data, "public.png" as CFString, 1, nil)
        else { throw Problem.cannotDraw }
        CGImageDestinationAddImage(writer, image, about)
        guard CGImageDestinationFinalize(writer) else { throw Problem.cannotDraw }
        return data as Data
    }

    // MARK: - PDF

    func pdf(_ merge: Merge) throws -> Data {
        // 连同原件整页画的：图片做的文档板，还有拼不好的页
        var whole = Set(order.pages.indices.filter { order.pages[$0].source != nil && document == nil })
        let sourced = order.pages.indices.filter { order.pages[$0].source != nil }
        guard let original = original, whole.count < sourced.count else { return try drawn(whole).data }
        let bytes = try Data(contentsOf: original, options: .mappedIfSafe)
        for _ in 0..<2 {
            let (sheets, places) = try drawn(whole)
            do {
                let made = try merge(bytes, sheets, plan(whole, places))
                let wrong = try wrongPages(made, sheets, places, whole)
                if wrong.isEmpty { return made }
                NSLog("白板外壳：Exporting 第 %@ 页拼出来和屏幕上不一样，整页重画", wrong.map { String($0 + 1) }.joined(separator: "、"))
                whole.formUnion(wrong)
            } catch {
                NSLog("白板外壳：Exporting 原件拼不了，全部重画：%@", error.localizedDescription)
                break
            }
        }
        return try drawn(Set(sourced)).data
    }

    /// 要画的几页画成一份 PDF，和每一页在里面的第几页。
    private func drawn(_ whole: Set<Int>) throws -> (data: Data, places: [Int: Int]) {
        let data = NSMutableData()
        guard let consumer = CGDataConsumer(data: data), let context = CGContext(consumer: consumer, mediaBox: nil, nil)
        else { throw Problem.cannotDraw }
        var places: [Int: Int] = [:]
        for (index, sheet) in order.pages.enumerated() {
            let alone = sheet.source == nil || whole.contains(index)
            guard alone || !sheet.draw.isEmpty else { continue }
            try autoreleasepool {
                var box = CGRect(x: 0, y: 0, width: sheet.paper[0], height: sheet.paper[1])
                let area = Data(bytes: &box, count: MemoryLayout<CGRect>.size)
                context.beginPDFPage([kCGPDFContextMediaBox: area] as CFDictionary)
                try paint(sheet, on: context, withSource: alone)
                context.endPDFPage()
            }
            places[index] = places.count
        }
        if places.isEmpty { // 一页也没有的 PDF 读不了
            context.beginPDFPage(nil)
            context.endPDFPage()
        }
        context.closePDF()
        return (data as Data, places)
    }

    private struct Plan: Encodable {
        let source: Int?
        let drawn: Int?
        let ink: [[Double]]
    }

    private func plan(_ whole: Set<Int>, _ places: [Int: Int]) throws -> String {
        let pages = order.pages.enumerated().map { index, sheet in
            Plan(source: whole.contains(index) ? nil : sheet.source, drawn: places[index], ink: sheet.ink)
        }
        return String(decoding: try JSONEncoder().encode(pages), as: UTF8.self)
    }

    /// 核对时每边最多这么多个点。没写字的页只看东西还在不在，用小图：几百页的也快
    private static let checked: (written: CGFloat, plain: CGFloat) = (800, 400)
    /// 有这么多个点明显不一样，就是写坏了
    private static let mostWrong = (written: 20, plain: 5)

    /// 拼好的和「原件上再画一遍笔迹」不一样的有哪些页。没写字的也看：原件写得不规范时，内核可能读漏了东西，页上会缺。
    private func wrongPages(_ made: Data, _ sheets: Data, _ places: [Int: Int], _ whole: Set<Int>) throws -> [Int] {
        guard let result = PDFDocument(data: made), result.pageCount == order.pages.count,
              let provider = CGDataProvider(data: sheets as CFData), let ink = CGPDFDocument(provider)
        else { throw Problem.cannotDraw }
        return order.pages.indices.filter { index in
            let sheet = order.pages[index]
            guard let source = sheet.source, !whole.contains(index) else { return false }
            return autoreleasepool {
                guard let page = result.page(at: index) else { return true }
                let over = places[index].flatMap { ink.page(at: $0 + 1) }
                let written = places[index] != nil
                if written && over == nil { return true }
                let most = written ? Exporting.checked.written : Exporting.checked.plain
                let scale = min(1, most / max(sheet.paper[0], sheet.paper[1]))
                let (wide, high) = (max(1, Int(sheet.paper[0] * scale)), max(1, Int(sheet.paper[1] * scale)))
                let area = CGRect(x: 0, y: 0, width: wide, height: high)
                guard let now = Exporting.bitmap(wide, high), let wanted = Exporting.bitmap(wide, high) else { return true }
                let size = PageDrawing.size(of: page)
                now.saveGState()
                Exporting.draw(page, in: area, on: now)
                now.restoreGState()
                original(source, in: area, on: wanted)
                if let over = over {
                    wanted.saveGState()
                    wanted.scaleBy(x: CGFloat(wide) / sheet.paper[0], y: CGFloat(high) / sheet.paper[1])
                    wanted.drawPDFPage(over)
                    wanted.restoreGState()
                }
                // 便笺、附件的图标要能点开，留在笔迹上面：不看
                for note in page.annotations where note.type == "Text" || note.type == "FileAttachment" {
                    let place = note.bounds.applying(page.transform(for: .cropBox))
                    let shown = place.applying(CGAffineTransform(scaleX: area.width / size.width, y: area.height / size.height))
                    for context in [now, wanted] { context.fill(shown) }
                }
                return Exporting.differ(now, wanted) > (written ? Exporting.mostWrong.written : Exporting.mostWrong.plain)
            }
        }
    }

    private static func differ(_ one: CGContext, _ other: CGContext) -> Int {
        guard let a = one.data, let b = other.data else { return Int.max }
        let count = one.bytesPerRow * one.height
        let left = UnsafeBufferPointer(start: a.assumingMemoryBound(to: UInt8.self), count: count)
        let right = UnsafeBufferPointer(start: b.assumingMemoryBound(to: UInt8.self), count: count)
        var wrong = 0
        for pixel in stride(from: 0, to: count - 3, by: 4)
        where (0..<3).contains(where: { abs(Int(left[pixel + $0]) - Int(right[pixel + $0])) > 80 }) {
            wrong += 1
        }
        return wrong
    }

    // MARK: - 一页

    /// 白底的图。
    private static func bitmap(_ wide: Int, _ high: Int) -> CGContext? {
        guard wide > 0, high > 0, let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                  data: nil, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
              )
        else { return nil }
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: wide, height: high))
        context.interpolationQuality = .high
        return context
    }

    /// 坐标是纸的（pt，左下角是原点）。``withSource``：原件的那一页也画上。
    private func paint(_ sheet: Sheet, on context: CGContext, withSource: Bool) throws {
        guard sheet.paper.count == 2, sheet.at.count == 3, sheet.frame.count == 2 else { throw Problem.unreadable }
        let (wide, high) = (sheet.paper[0], sheet.paper[1])
        context.saveGState()
        defer { context.restoreGState() }
        if let back = sheet.back {
            context.setFillColor(Exporting.color(back))
            context.fill(CGRect(x: 0, y: 0, width: wide, height: high))
        }
        if withSource, let source = sheet.source {
            original(source, in: CGRect(x: 0, y: 0, width: wide, height: high), on: context)
        }
        // 从这里起是页框的坐标：左上角是原点，y 向下
        context.translateBy(x: sheet.at[1], y: high - sheet.at[2])
        context.scaleBy(x: sheet.at[0], y: -sheet.at[0])
        context.clip(to: CGRect(x: 0, y: 0, width: sheet.frame[0], height: sheet.frame[1]))
        for mark in sheet.draw {
            context.saveGState()
            if mark.text != nil {
                write(mark, on: context)
            } else if mark.picture != nil {
                paste(mark, on: context)
            } else {
                try ink(mark, on: context)
            }
            context.restoreGState()
        }
    }

    private func original(_ index: Int, in area: CGRect, on context: CGContext) {
        if let page = document?.page(at: index) {
            Exporting.draw(page, in: area, on: context)
        } else if let photo = photo {
            context.draw(photo, in: area)
        }
    }

    private static func draw(_ page: PDFPage, in area: CGRect, on context: CGContext) {
        let size = PageDrawing.size(of: page)
        guard size.width > 0, size.height > 0 else { return }
        context.saveGState()
        context.scaleBy(x: area.width / size.width, y: area.height / size.height)
        page.draw(with: .cropBox, to: context)
        context.restoreGState()
    }

    private static func color(_ hex: String) -> CGColor {
        let value = UInt32(hex.dropFirst(), radix: 16) ?? 0
        let part = { (shift: UInt32) in CGFloat(value >> shift & 255) / 255 }
        return CGColor(srgbRed: part(16), green: part(8), blue: part(0), alpha: 1)
    }

    private func ink(_ mark: Mark, on context: CGContext) throws {
        let everything = CGRect(x: -1e6, y: -1e6, width: 2e6, height: 2e6)
        for span in mark.not ?? [] {
            context.addRect(everything)
            context.addPath(try path(span))
            context.clip(using: .evenOdd)
        }
        context.setBlendMode([CGBlendMode.normal, .darken, .lighten][min(max(mark.blend ?? 0, 0), 2)])
        context.setAlpha(mark.alpha ?? 1)
        context.setFillColor(Exporting.color(mark.fill ?? "#000000"))
        for span in mark.paths ?? [] {
            context.addPath(try path(span))
            context.fillPath()
        }
    }

    private func path(_ span: [Int]) throws -> CGPath {
        guard span.count == 2, span[0] >= 0, span[1] >= 0, span[0] + span[1] <= points.count else { throw Problem.unreadable }
        let path = CGMutablePath()
        let end = span[0] + span[1]
        var at = span[0]
        while at < end {
            let kind = Int(points[at])
            let count = [2, 2, 4, 6, 0]
            guard count.indices.contains(kind), at + count[kind] < end else { throw Problem.unreadable }
            let p = { [points, at] (n: Int) in CGPoint(x: CGFloat(points[at + 1 + 2 * n]), y: CGFloat(points[at + 2 + 2 * n])) }
            switch kind {
            case 0: path.move(to: p(0))
            case 1: path.addLine(to: p(0))
            case 2: path.addQuadCurve(to: p(1), control: p(0))
            case 3: path.addCurve(to: p(2), control1: p(0), control2: p(1))
            default: path.closeSubpath()
            }
            at += 1 + count[kind]
        }
        return path
    }

    /// 排版时用的字号，和 text.js 的 ``MEASURE_SIZE`` 一样
    private static let textSize: CGFloat = 100

    /// 一段字：换行由网页排好，这里照它量的宽度画，字宽差的一点点拉齐。
    private func write(_ mark: Mark, on context: CGContext) {
        guard let text = mark.text, let zoom = mark.zoom, !text.isEmpty else { return }
        let name = mark.bold == true ? "PingFangSC-Semibold" : "PingFangSC-Regular"
        let looks: [NSAttributedString.Key: Any] = [
            NSAttributedString.Key(kCTFontAttributeName as String): CTFontCreateWithName(name as CFString, Exporting.textSize, nil),
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): Exporting.color(mark.color ?? "#000000"),
        ]
        let line = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: looks))
        let own = CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil))
        let stretch = own > 0 ? (mark.width ?? own) / own : 1
        context.translateBy(x: mark.x ?? 0, y: mark.y ?? 0)
        context.scaleBy(x: zoom * (0.8...1.25 ~= stretch ? stretch : 1), y: -zoom)
        context.textMatrix = .identity
        context.textPosition = .zero
        CTLineDraw(line, context)
    }

    private func paste(_ mark: Mark, on context: CGContext) {
        guard let src = mark.picture, let box = mark.box, let turn = mark.turn, let part = mark.part,
              box.count == 4, turn.count == 4, part.count == 4, part[2] > 0, part[3] > 0
        else { return }
        let (wide, high) = (box[2] - box[0], box[3] - box[1])
        guard let image = load(src) else {
            context.setFillColor(Exporting.color(mark.missing ?? "#d9d9de"))
            context.fill(CGRect(x: box[0], y: box[1], width: wide, height: high))
            return
        }
        // 裁掉的不写进文件；取整多出来的不到一个像素，由下面的框剪掉
        let size = CGSize(width: image.width, height: image.height)
        let wanted = CGRect(x: part[0] * size.width, y: part[1] * size.height, width: part[2] * size.width, height: part[3] * size.height)
        let kept = wanted.integral.intersection(CGRect(origin: .zero, size: size))
        guard let cut = kept.size == size ? image : image.cropping(to: kept) else { return }
        let shown = kept.size != size && PageDrawing.isPhoto(image.utType) ? PageDrawing.packed(cut) : cut
        let sideways = turn[0] == 0
        let (w, h) = sideways ? (high, wide) : (wide, high)
        context.translateBy(x: box[0] + wide / 2, y: box[1] + high / 2)
        context.concatenate(CGAffineTransform(a: turn[0], b: turn[1], c: turn[2], d: turn[3], tx: 0, ty: 0))
        context.clip(to: CGRect(x: -w / 2, y: -h / 2, width: w, height: h))
        let (sx, sy) = (w / wanted.width, h / wanted.height)
        context.translateBy(x: -w / 2 + (kept.minX - wanted.minX) * sx, y: -h / 2 + (kept.maxY - wanted.minY) * sy)
        context.scaleBy(x: 1, y: -1)
        context.interpolationQuality = .high
        context.draw(shown, in: CGRect(x: 0, y: 0, width: kept.width * sx, height: kept.height * sy))
    }

    private func load(_ src: String) -> CGImage? {
        if let known = pictures.object(forKey: src as NSString) { return known }
        guard let file = picture(src), let image = PageDrawing.photo(file) else {
            NSLog("白板外壳：Exporting 图片 %@ 不在或读不出来，画成灰框", src)
            return nil
        }
        pictures.setObject(image, forKey: src as NSString)
        return image
    }
}
