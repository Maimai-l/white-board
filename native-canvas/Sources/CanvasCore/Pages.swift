import Foundation

/// 一张要准备的页图。
public struct PageImage: Hashable {
    public enum Kind: Hashable {
        /// 小图：翻得快时先看到它
        case small
        /// 整页，一般就是现在的比例
        case whole
        /// 放得很大时整页太占内存，只画看得见的这一片
        case part
    }

    public var page: Int
    public var kind: Kind
    public var width: Int
    public var height: Int
    /// 在页里的位置，像素；整页时是 0
    public var x = 0
    public var y = 0
    /// 每个世界单位几个像素
    public var pixels: Double

    public var bytes: Int { width * height * 4 }
}

/// 文档的页怎么排、要准备哪些页图。页自上而下排、居中、间隔 24，和网页一样（whiteboard/docs.py 的 layout）。
public struct Pages {
    public static let gap = 24.0
    static let smallWidth = 640.0
    /// 一页最多多少像素：再大就只画看得见的一片。A4 铺满 2732 像素宽是 1056 万
    static let most = 12_000_000.0
    /// 清楚的页图一共最多占多少内存
    static let memory = 200 << 20

    public let boxes: [Box]
    public let bounds: Box

    /// 页的大小，pt。
    public init?(_ sizes: [Point]) {
        guard let widest = sizes.map(\.x).max(), widest > 0 else { return nil }
        var y = 0.0
        boxes = sizes.map { size in
            defer { y += size.y + Pages.gap }
            return Box((widest - size.x) / 2, y, size.x, size.y)
        }
        bounds = Box(0, 0, widest, y - Pages.gap)
    }

    public func visible(_ view: Box) -> [Int] { boxes.indices.filter { boxes[$0].meets(view) } }

    /// 离屏幕中间最近的一页，从 0 起。
    public func current(_ view: Box) -> Int {
        let middle = (view.min.y + view.max.y) / 2
        func off(_ i: Int) -> Double { max(boxes[i].min.y - middle, middle - boxes[i].max.y, 0) }
        return boxes.indices.min { off($0) < off($1) } ?? 0
    }

    func image(_ page: Int, _ kind: PageImage.Kind, pixels: Double) -> PageImage {
        let box = boxes[page]
        return PageImage(page: page, kind: kind, width: max(1, Int((box.width * pixels).rounded())),
                         height: max(1, Int((box.height * pixels).rounded())), pixels: pixels)
    }

    func small(_ page: Int) -> PageImage { image(page, .small, pixels: Pages.smallWidth / boxes[page].width) }

    /// 要准备的页图，先要的在前。moving 是手还在动或者还在滑：那时不画清楚的，免得路过的页抢在前面；
    /// down 是正往后翻。
    public func wanted(_ view: Box, pixels: Double, moving: Bool, down: Bool) -> [PageImage] {
        let seen = visible(view)
        guard let first = seen.first, let last = seen.last else { return [] }
        let ahead = down ? [last + 1, last + 2, first - 1] : [first - 1, first - 2, last + 1]
        let near = ahead.filter(boxes.indices.contains)
        var out = seen.map(small)
        if !moving {
            for page in seen {
                let most = min(1, (Pages.most / (boxes[page].width * boxes[page].height * pixels * pixels)).squareRoot())
                out.append(image(page, .whole, pixels: pixels * most))
                if most < 1 { out.append(part(page, view, pixels: pixels)) }
            }
        }
        out += near.map(small)
        if !moving {
            var bytes = out.filter { $0.kind != .small }.reduce(0) { $0 + $1.bytes }
            for page in near {
                let one = image(page, .whole, pixels: pixels)
                bytes += one.bytes
                if bytes <= Pages.memory && Double(one.width) * Double(one.height) <= Pages.most { out.append(one) }
            }
        }
        for page in [last + 3, last + 4, first - 3, first - 2] where boxes.indices.contains(page) && !near.contains(page) {
            out.append(small(page))
        }
        return out
    }

    /// 这一页看得见的一片，四周多画一点。
    func part(_ page: Int, _ view: Box, pixels: Double) -> PageImage {
        let box = boxes[page], more = view.grown(view.width * 0.1)
        let low = pointwiseMax((more.min - box.min) * pixels, Point(0, 0)).rounded(.down)
        let high = pointwiseMin((more.max - box.min) * pixels, Point(box.width, box.height) * pixels).rounded(.up)
        var out = image(page, .part, pixels: pixels)
        (out.x, out.y) = (Int(low.x), Int(low.y))
        (out.width, out.height) = (max(1, Int(high.x - low.x)), max(1, Int(high.y - low.y)))
        return out
    }

    /// 一张页图盖住世界里的哪一片。
    public func place(_ image: PageImage) -> Box {
        let box = boxes[image.page]
        guard image.kind == .part else { return box }
        let low = box.min + Point(Double(image.x), Double(image.y)) / image.pixels
        return Box(low.x, low.y, Double(image.width) / image.pixels, Double(image.height) / image.pixels)
    }
}
