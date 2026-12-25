import Foundation

/// Pencil 的一个采样，坐标是画布里的 pt。字段的意思和外壳交给网页的一样（docs/ipad-shell.md 5.1 节）。
public struct PenSample: Equatable {
    public var time: Double
    public var at: Point
    /// 力度 ÷ 最大力度，0 到 1
    public var pressure: Double
    /// 笔身和屏幕的夹角，弧度，π/2 是竖直
    public var altitude: Double
    /// 力度还是估计值时，更新用的编号
    public var update: Int?

    public init(time: Double, at: Point, pressure: Double, altitude: Double = .pi / 2, update: Int? = nil) {
        self.time = time
        self.at = at
        self.pressure = pressure
        self.altitude = altitude
        self.update = update
    }
}

/// 正在写的一笔：采样怎么变成笔迹的点。规则和常数同 input.js（addSample、endDraw、shellUpdate、shellPredict）。
public struct Pen {
    static let minStepPixels = 1.2
    static let settle = 0.3
    static let settlePixels = 1.5
    static let smooth = 0.35
    static let noPressure = 0.75

    public private(set) var stroke: Stroke
    let limits: Box?
    var smoothed: Double
    var lastPressure: Double
    /// 每个采样的力度，不管有没有落成点：更新到了要从那个采样起重算。
    struct Force {
        var target: Double
        var smoothed: Double
        /// 落成的点是第几个
        var point: Int?
        /// 还在等更新的话，是笔身的角度
        var waiting: Double?
    }
    var forces: [Force] = []
    var waiting: [Int: (index: Int, sample: PenSample)] = [:]

    public init(_ sample: PenSample, view: Viewport, tool: Tool, color: UInt32, width: Double, limits: Box?) {
        stroke = Stroke(points: [], tool: tool, color: color, width: width * tool.widthScale)
        if tool == .pen { stroke.tip = Outline.penTip }
        stroke.open = true
        self.limits = limits
        lastPressure = max(0, sample.pressure)
        smoothed = 0
        smoothed = target(sample)
        note(sample)
        keep(at: view.toWorld(sample.at))
    }

    /// 笔身放平时笔迹变宽。
    static func tilted(_ pressure: Double, _ altitude: Double) -> Double {
        let tilt = 1 - min(.pi / 2, max(0, altitude)) / (.pi / 2)
        return min(1, max(0, pressure * (1 + tilt * 0.45)))
    }

    /// 报过正压感之后的 0 是掉读数，沿用上一次的；一次都没报过才算没有压感。
    func target(_ sample: PenSample) -> Double {
        let raw = sample.pressure > 0 ? sample.pressure
            : lastPressure > 0 ? lastPressure : Outline.pressure(forFactor: Pen.noPressure)
        return Pen.tilted(raw, sample.altitude)
    }

    func inside(_ p: Point) -> Point {
        guard let limits = limits else { return p }
        return pointwiseMin(pointwiseMax(p, limits.min), limits.max)
    }

    mutating func note(_ sample: PenSample) {
        if let update = sample.update { waiting[update] = (forces.count, sample) }
        forces.append(Force(target: target(sample), smoothed: smoothed, waiting: sample.update == nil ? nil : sample.altitude))
    }

    mutating func keep(at world: Point) {
        let at = inside(world)
        forces[forces.count - 1].point = stroke.points.count
        stroke.points.append(InkPoint(at.x, at.y, smoothed))
    }

    public mutating func move(_ sample: PenSample, view: Viewport) {
        if sample.pressure > 0 { lastPressure = sample.pressure }
        smoothed += (target(sample) - smoothed) * Pen.smooth
        note(sample)
        let world = view.toWorld(sample.at)
        let step = inside(world) - stroke.points[stroke.points.count - 1].at
        let least = Pen.minStepPixels / view.scale
        if step.x * step.x + step.y * step.y < least * least { return }
        keep(at: world)
    }

    /// 力度的准确值到了。平滑是一个接一个往下算的，后面的都要跟着重算；还在等更新的采样自己带的力度是旧的，
    /// 先按刚收到的这个算。
    public mutating func update(_ number: Int, pressure: Double?, altitude: Double?) {
        guard let entry = waiting.removeValue(forKey: number) else { return }
        let force = min(1, pressure ?? entry.sample.pressure)
        guard force > 0 else { return }
        forces[entry.index].waiting = nil
        forces[entry.index].target = Pen.tilted(force, altitude ?? entry.sample.altitude)
        for i in entry.index..<forces.count {
            if let altitude = forces[i].waiting { forces[i].target = Pen.tilted(force, altitude) }
            let before = i == 0 ? forces[i].target : forces[i - 1].smoothed
            forces[i].smoothed = before + (forces[i].target - before) * Pen.smooth
            if let point = forces[i].point { stroke.points[point].pressure = forces[i].smoothed }
        }
        smoothed = forces[forces.count - 1].smoothed
    }

    /// 抬笔：补上最后的位置，再砍掉停住之后挤在一起的几个点。
    public mutating func lift(_ sample: PenSample, view: Viewport) -> Stroke {
        let at = inside(view.toWorld(sample.at))
        stroke.points.append(InkPoint(at.x, at.y, smoothed))
        let count = stroke.points.count
        if count >= 3 {
            let limit = min(stroke.width / 2 * Pen.settle, Pen.settlePixels / view.scale)
            var keep = count - 1
            while keep > 1 {
                let d = stroke.points[keep - 1].at - at
                if d.x * d.x + d.y * d.y > limit * limit { break }
                keep -= 1
            }
            if keep < count - 1 { stroke.points.removeLast(count - keep - 1) }
        }
        stroke.open = false
        return stroke
    }

    /// 屏幕上画的：这一笔，加上系统预测的几个点。预测的点不留在笔迹里。
    public func shown(predicted: [PenSample], view: Viewport) -> Stroke {
        var out = stroke
        var pressure = smoothed
        for sample in predicted {
            pressure += (target(sample) - pressure) * Pen.smooth
            let at = inside(view.toWorld(sample.at))
            out.points.append(InkPoint(at.x, at.y, pressure))
        }
        return out
    }
}
