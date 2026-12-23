import Foundation

/// 世界坐标和屏幕坐标（pt）的换算。规则和常数同 viewport.js。
public struct Viewport: Equatable {
    public static let minScale = 0.05
    public static let maxScale = 8.0

    /// 屏幕 = 世界 × scale + offset
    public var scale = 1.0
    public var offset = Point(0, 0)

    public init(scale: Double = 1, offset: Point = Point(0, 0)) {
        self.scale = scale
        self.offset = offset
    }

    public func toScreen(_ p: Point) -> Point { p * scale + offset }
    public func toWorld(_ p: Point) -> Point { (p - offset) / scale }

    public func visible(_ size: Point) -> Box { Box(min: toWorld(Point(0, 0)), max: toWorld(size)) }

    public mutating func zoom(by factor: Double, at p: Point) {
        let next = min(Viewport.maxScale, max(Viewport.minScale, scale * factor))
        offset = p - (p - offset) * (next / scale)
        scale = next
    }

    /// 按页宽铺满，停在页首。
    public mutating func fitWidth(_ limits: Box, _ size: Point) {
        scale = min(Viewport.maxScale, max(Viewport.minScale, size.x / max(1, limits.width)))
        offset = Point(size.x / 2 - (limits.min.x + limits.max.x) / 2 * scale, -limits.min.y * scale)
    }

    /// 左右不划出纸外（纸比屏幕窄时居中），上下最多空出屏幕的一成。
    public mutating func clamp(to limits: Box, _ size: Point) {
        let width = limits.width * scale, left = limits.min.x * scale
        offset.x = width <= size.x ? (size.x - width) / 2 - left : min(-left, max(size.x - width - left, offset.x))
        let highest = size.y * 0.1 - limits.min.y * scale
        let lowest = size.y * 0.9 - limits.max.y * scale
        offset.y = max(min(offset.y, highest), min(lowest, highest))
    }
}

/// 手指拖动、双指缩放和松手后的滑动。规则和常数同 input-gesture.js：先按网页的手感做，比的才是绘制本身。
public struct Gesture {
    static let window = 0.120
    static let minSpeed = 350.0
    static let maxSpeed = 4000.0
    static let decay = 0.220
    static let stop = 15.0

    var fingers: [(id: Int, at: Point)] = []
    var middle: Point?
    var spread = 0.0
    var moves: [(time: Double, by: Point)] = []
    var moved = Point(0, 0)
    public private(set) var zoomed = false

    public init() {}

    public var active: Bool { !fingers.isEmpty }

    mutating func measure() {
        guard !fingers.isEmpty else { return }
        middle = fingers.reduce(Point(0, 0)) { $0 + $1.at } / Double(fingers.count)
        spread = 0
        if fingers.count >= 2 {
            let d = fingers[0].at - fingers[1].at
            spread = hypot(d.x, d.y)
        }
    }

    public mutating func down(_ id: Int, at p: Point) {
        if fingers.isEmpty {
            self = Gesture()
        }
        fingers.append((id, p))
        measure()
    }

    /// 同一刻动了的手指一起给，中点和间距只算一次。
    public mutating func move(_ all: [(id: Int, at: Point)], time: Double, view: inout Viewport) {
        guard let before = middle else { return }
        let was = spread
        var any = false
        for one in all {
            if let i = fingers.firstIndex(where: { $0.id == one.id }) {
                fingers[i].at = one.at
                any = true
            }
        }
        guard any else { return }
        measure()
        let by = middle! - before
        view.offset += by
        moved += by
        moves.append((time, by))
        moves.removeAll { time - $0.time > Gesture.window }
        if was > 0 && spread > 0 {
            view.zoom(by: spread / was, at: middle!)
            zoomed = true
        }
    }

    /// 抬起一根。全抬起时返回松手的速度（pt/s），不够快是 nil。
    public mutating func up(_ id: Int, time: Double) -> Point? {
        guard fingers.contains(where: { $0.id == id }) else { return nil }
        fingers.removeAll { $0.id == id }
        guard fingers.isEmpty else {
            measure()
            return nil
        }
        middle = nil
        let recent = moves.filter { time - $0.time <= Gesture.window }
        moves = []
        guard recent.count >= 2, time > recent[0].time else { return nil }
        let speed = recent.reduce(Point(0, 0)) { $0 + $1.by } / (time - recent[0].time)
        let size = hypot(speed.x, speed.y)
        guard size >= Gesture.minSpeed else { return nil }
        return size > Gesture.maxSpeed ? speed * (Gesture.maxSpeed / size) : speed
    }

    /// 笔落下：手掌刚拖出来的那一点位移退回去。
    public mutating func cancel(view: inout Viewport) {
        if active && !zoomed { view.offset -= moved }
        self = Gesture()
    }
}

/// 松手后的滑动：速度按指数衰减。
public struct Glide {
    public private(set) var speed: Point

    public init(_ speed: Point) { self.speed = speed }

    /// 走一帧，返回位移；停下来返回 nil。
    public mutating func step(_ seconds: Double) -> Point? {
        guard hypot(speed.x, speed.y) >= Gesture.stop else { return nil }
        let dt = min(0.032, max(0, seconds))
        let by = speed * dt
        speed *= exp(-dt / Gesture.decay)
        return by
    }
}
