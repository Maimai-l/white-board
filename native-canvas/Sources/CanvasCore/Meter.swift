import Foundation

/// 屏幕角上的数字。前三个的算法和网页版诊断面板（perf.js）一样，才能直接比：
///
/// - 帧率：最近 3 秒里相邻两帧间隔的平均，换成每秒几帧；最长：其中最大的一次间隔。
/// - 渲染：主线程一帧花的时间，每次取旧值的八成加新值的两成。
///
/// 网页版没有后面几个：
///
/// - 显卡：一帧的绘制命令在显卡上花的时间。
/// - 延迟：最近一个真实采样的时间（系统打的时间戳），到画着它的那一帧显示出来（CAMetalDrawable 的
///   presentedTime）。不含笔尖碰到屏幕到系统打上时间戳、和屏幕像素变色的那两小段，所以叫估计。
/// - 预测提前：这一帧画到了那个采样之后多久，靠的是系统预测的点。
public struct Meter {
    static let window = 3.0

    var frames: [(time: Double, gap: Double)] = []
    var latencies: [(time: Double, delay: Double, lead: Double)] = []
    var last: Double?
    public private(set) var render = 0.0
    public private(set) var gpu = 0.0

    public init() {}

    /// 一帧。停下来不画的那段时间不算一帧：停下时调 rest。
    public mutating func frame(at time: Double, render seconds: Double) {
        if let last = last, time > last { frames.append((time, time - last)) }
        last = time
        render = render * 0.8 + seconds * 0.2
        frames.removeAll { time - $0.time > Meter.window }
    }

    public mutating func rest() { last = nil }
    public mutating func gpu(_ seconds: Double) { gpu = gpu * 0.8 + seconds * 0.2 }

    public mutating func shown(at time: Double, sampled: Double, lead: Double) {
        guard time > sampled else { return }
        latencies.append((time, time - sampled, lead))
        latencies.removeAll { time - $0.time > Meter.window }
    }

    public var framesPerSecond: Double {
        frames.isEmpty ? 0 : Double(frames.count) / frames.reduce(0) { $0 + $1.gap }
    }
    public var longest: Double { frames.map(\.gap).max() ?? 0 }

    static func middle(_ values: [Double]) -> Double? { values.isEmpty ? nil : values.sorted()[values.count / 2] }
    public var latency: Double? { Meter.middle(latencies.map(\.delay)) }
    public var worstLatency: Double? { latencies.map(\.delay).max() }
    public var lead: Double? { Meter.middle(latencies.map(\.lead)) }
}
