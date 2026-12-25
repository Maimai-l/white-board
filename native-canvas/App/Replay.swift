import CanvasCore
import CanvasRender
import UIKit

/// 自动操作一遍并记下数字：启动参数 -replay。网页那边做一样动作的是 compare/page.js，改一边要改另一边。走的是手指和 Pencil 的同一条路，
/// 只是采样由程序按时间生成，所以量到的延迟里没有触摸屏和系统那一段。
final class Replay {
    struct Step {
        let name: String
        let sample: ViewController.Sample
        let seconds: Double
        /// 每帧调一次，给这一步开始之后的秒数和现在的时间
        let run: (CanvasView, Double, Double) -> Void
    }

    private let view: CanvasView
    private let open: (ViewController.Sample) -> Void
    private var steps: [Step]
    private var began: Double?
    private var lines: [String] = []
    private var lastSample = 0.0
    private var flicking = false

    init(_ view: CanvasView, open: @escaping (ViewController.Sample) -> Void) {
        (self.view, self.open) = (view, open)
        steps = []
        steps = [
            Step(name: "写字", sample: .board, seconds: 4) { [unowned self] in self.write($0, $1, $2) },
            Step(name: "拖动", sample: .board, seconds: 4) { view, at, now in
                if at < 0.02 { view.fingerDown(1, at: Point(600, 400)) }
                view.fingersMoved([(1, Point(600 - 300 * sin(at * 2), 400 - 200 * sin(at * 3)))], time: now)
            },
            Step(name: "缩放", sample: .board, seconds: 4) { view, at, now in
                if at < 0.02 {
                    view.fingerDown(1, at: Point(500, 400))
                    view.fingerDown(2, at: Point(700, 400))
                }
                let half = 100 * (1 + 0.8 * sin(at * 3))
                view.fingersMoved([(1, Point(600 - half, 400)), (2, Point(600 + half, 400))], time: now)
            },
            // 四分之一秒划半屏，松手滑四分之一秒，再划
            Step(name: "翻页", sample: .paper, seconds: 4) { [unowned self] view, at, now in
                let phase = at.truncatingRemainder(dividingBy: 0.5) / 0.25
                let p = Point(600, 700 - 500 * min(1, phase))
                if phase < 1, !self.flicking { view.fingerDown(1, at: p) }
                if phase < 1 || self.flicking { view.fingersMoved([(1, p)], time: now) }
                if phase >= 1, self.flicking { view.fingerUp(1, time: now) }
                self.flicking = phase < 1
            },
        ]
        next()
    }

    private func next() {
        guard let step = steps.first else {
            view.beforeFrame = nil
            view.accessibilityValue = lines.joined(separator: "\n")
            for line in lines { NSLog("Replay %@", line) }
            return
        }
        open(step.sample)
        began = nil
        view.beforeFrame = { [weak self] now in self?.frame(step, now) }
        view.redraw()
    }

    private func frame(_ step: Step, _ now: Double) {
        if began == nil {
            // 先让这块板画完、稳一秒
            began = now + 1
            lastSample = 0
        }
        let at = now - began!
        view.redraw()
        guard at >= 0 else { return view.resetMeter() }
        if at < step.seconds { return step.run(view, at, now) }
        let meter = view.meter
        func ms(_ v: Double?) -> String { v.map { String(format: "%.1f", $0 * 1000) } ?? "无" }
        lines.append("\(step.name)：帧率 \(String(format: "%.0f", meter.framesPerSecond))，最长 \(ms(meter.longest)) ms，渲染 \(ms(meter.render)) ms，"
            + "显卡 \(ms(meter.gpu)) ms，延迟 \(ms(meter.latency)) ms，内存 \(NumbersView.memory() >> 20) MB，"
            + "停在 \(Int(view.canvas.view.offset.x)) \(Int(view.canvas.view.offset.y))")
        if step.name == "写字" { view.penUp(sample(at, now)) }
        for finger in [1, 2] { view.fingerUp(finger, time: now + 1) }
        steps.removeFirst()
        next()
    }

    /// 一笔每秒 240 个采样的长线，每一秒抬一次笔。
    private func write(_ view: CanvasView, _ at: Double, _ now: Double) {
        let stroke = at.rounded(.down)
        if lastSample < stroke || lastSample == 0 {
            if lastSample > 0 { view.penUp(sample(lastSample, now - at + lastSample)) }
            _ = view.penDown(sample(max(at, 0.001), now))
            lastSample = max(at, 0.001)
            return
        }
        var samples: [PenSample] = []
        while lastSample + 1.0 / 240 <= at {
            lastSample += 1.0 / 240
            samples.append(sample(lastSample, now - at + lastSample))
        }
        view.penMove(samples, predicted: (1...4).map { sample(at + Double($0) / 240, now + Double($0) / 240) })
    }

    private func sample(_ at: Double, _ time: Double) -> PenSample {
        PenSample(time: time, at: Point(60 + at.truncatingRemainder(dividingBy: 1) * 700, 200 + at * 40 + 60 * sin(at * 14)),
                  pressure: 0.35 + 0.2 * sin(at * 9), altitude: 1)
    }
}
