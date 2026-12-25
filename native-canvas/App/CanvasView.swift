import CanvasCore
import CanvasRender
import QuartzCore
import UIKit

/// 画布：接触摸，按屏幕的刷新一帧帧画。
///
/// 为什么直接接触摸、用 Metal 画，见 README.zh-CN.md 的「为什么不用 PencilKit」。
final class CanvasView: UIView {
    /// 写字用的笔
    struct Ink {
        var tool = Tool.pen
        var color: UInt32 = 0x1c1c1e
        var width = 3.0
    }

    /// 笔抬起之后这么久以内落下的手指当成手掌，和网页一样
    static let palmGrace = 0.5
    /// 停下来多少帧没东西可画，就不再跟着屏幕刷新
    static let idleFrames = 20

    let canvas: Canvas
    var ink = Ink()
    private(set) var meter = Meter()
    /// 手指也能写：模拟器里没有 Pencil，测试用
    var fingerWrites = false
    /// 每帧画之前调用，自动操作（Replay.swift）用
    var beforeFrame: ((CFTimeInterval) -> Void)?

    private var metal: CAMetalLayer { layer as! CAMetalLayer }
    private var link: CADisplayLink?
    private var dirty = true
    private var idle = 0
    private var lastTick: CFTimeInterval = 0

    private var pen: Pen?
    var isWriting: Bool { pen != nil }
    private var penTouch: UITouch?
    private var predicted: [PenSample] = []
    private var lastPen = -Double.infinity
    /// 还没画上屏的最新一个采样的时间
    private var newest: Double?

    private var hand = Gesture()
    private var glide: Glide?

    override class var layerClass: AnyClass { CAMetalLayer.self }

    init(gpu: GPU) {
        canvas = Canvas(gpu)
        super.init(frame: .zero)
        isMultipleTouchEnabled = true
        isExclusiveTouch = false
        metal.device = gpu.device
        metal.pixelFormat = GPU.format
        metal.colorspace = CGColorSpace(name: CGColorSpace.sRGB)
        // 不透明、上面不盖别的视图：系统才可能不经过合成，直接送到屏幕（WWDC19 221）
        metal.isOpaque = true
        metal.framebufferOnly = true
        isAccessibilityElement = true
        accessibilityIdentifier = "canvas"
        accessibilityLabel = "画布"
        // 收起时后台不能用显卡，用了会被系统杀掉
        let center = NotificationCenter.default
        center.addObserver(self, selector: #selector(sleep), name: UIApplication.didEnterBackgroundNotification, object: nil)
        center.addObserver(self, selector: #selector(wake), name: UIApplication.willEnterForegroundNotification, object: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("不从 storyboard 建") }

    // MARK: - 内容

    private(set) var showsDocument = false

    func showBoard(_ strokes: [Stroke]) {
        cancelTouches()
        canvas.document = nil
        canvas.ink.clear()
        for stroke in strokes { canvas.ink.add(stroke) }
        canvas.view = Viewport()
        showsDocument = false
        redraw()
    }

    func showDocument(_ document: Document) {
        cancelTouches()
        document.onImage = { [weak self] in self?.redraw() }
        canvas.document = document
        canvas.ink.clear()
        showsDocument = true
        canvas.view.fitWidth(document.pages.bounds, size)
        redraw()
    }

    var size: Point { Point(Double(bounds.width), Double(bounds.height)) }
    private var density: Double { Double(metal.contentsScale) }

    override func layoutSubviews() {
        super.layoutSubviews()
        metal.contentsScale = window?.screen.nativeScale ?? UIScreen.main.nativeScale
        let want = CGSize(width: (bounds.width * metal.contentsScale).rounded(), height: (bounds.height * metal.contentsScale).rounded())
        guard want != metal.drawableSize, want.width > 0, want.height > 0 else { return }
        let before = Double(metal.drawableSize.width) / density
        metal.drawableSize = want
        if let pages = canvas.document?.pages {
            // 转屏：原来铺满宽度的照样铺满，停在同一处
            let top = canvas.view.toWorld(Point(0, 0)).y
            if before > 0 { canvas.view.scale *= size.x / before }
            canvas.view.offset.y = -top * canvas.view.scale
            canvas.view.clamp(to: pages.bounds, size)
        }
        redraw()
    }

    // MARK: - 一帧帧画

    func redraw() {
        dirty = true
        idle = 0
        guard link == nil, window != nil, UIApplication.shared.applicationState != .background else { return }
        let link = CADisplayLink(target: self, selector: #selector(tick))
        let most = Float((window?.screen ?? .main).maximumFramesPerSecond)
        link.preferredFrameRateRange = CAFrameRateRange(minimum: min(60, most), maximum: most, preferred: most)
        link.add(to: .main, forMode: .common)
        self.link = link
        lastTick = 0
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        window == nil ? sleep() : redraw()
    }

    @objc private func sleep() {
        link?.invalidate()
        link = nil
        meter.rest()
    }

    @objc private func wake() { redraw() }

    @objc private func tick(_ link: CADisplayLink) {
        beforeFrame?(link.timestamp)
        if let by = glide?.step(lastTick > 0 ? link.timestamp - lastTick : link.duration) {
            canvas.view.offset += by
            clamp()
            dirty = true
        } else if glide != nil {
            glide = nil
            dirty = true // 停稳了：补上清楚的页图和外面一圈
        }
        lastTick = link.timestamp
        guard dirty else {
            meter.rest() // 没东西可画，不算慢
            idle += 1
            if idle > CanvasView.idleFrames && beforeFrame == nil { sleep() }
            return
        }
        idle = 0
        guard let drawable = metal.nextDrawable(), let commands = canvas.gpu.queue.makeCommandBuffer() else {
            return NSLog("CanvasView.tick 这一帧没拿到可以画的图")
        }
        let began = CACurrentMediaTime()
        dirty = false
        canvas.writing = pen?.shown(predicted: predicted, view: canvas.view)
        let motion: Canvas.Motion = hand.zoomed && hand.active ? .zooming : hand.active || glide != nil ? .dragging : .still
        do {
            if try canvas.draw(into: drawable.texture, size: size, density: density, motion: motion, commands) { dirty = true }
        } catch {
            NSLog("CanvasView.tick 画不出来：%@", String(describing: error))
        }
        if let sampled = newest {
            let lead = max(0, (predicted.last?.time ?? sampled) - sampled)
            newest = nil
            #if targetEnvironment(simulator)
            // 模拟器不报哪一刻显示出来：按这一帧该显示的时间算，偏小
            let shown = link.targetTimestamp
            commands.addCompletedHandler { [weak self] _ in
                DispatchQueue.main.async { self?.meter.shown(at: max(shown, CACurrentMediaTime()), sampled: sampled, lead: lead) }
            }
            #else
            drawable.addPresentedHandler { [weak self] drawable in
                let shown = drawable.presentedTime
                DispatchQueue.main.async { self?.meter.shown(at: shown, sampled: sampled, lead: lead) }
            }
            #endif
        }
        commands.addCompletedHandler { [weak self] done in
            if let error = done.error { NSLog("CanvasView.tick 显卡出错：%@", String(describing: error)) }
            let took = done.gpuEndTime - done.gpuStartTime
            DispatchQueue.main.async { self?.meter.gpu(took) }
        }
        commands.present(drawable)
        commands.commit()
        meter.frame(at: link.timestamp, render: CACurrentMediaTime() - began)
    }

    func resetMeter() { meter = Meter() }

    private func clamp() {
        if let pages = canvas.document?.pages { canvas.view.clamp(to: pages.bounds, size) }
    }

    // MARK: - 笔

    /// 能不能从这里写起：文档只能写在页上。返回写到哪里为止。
    private func paper(at p: Point) -> (writable: Bool, limits: Box?) {
        guard let pages = canvas.document?.pages else { return (true, nil) }
        let world = canvas.view.toWorld(p)
        let page = pages.boxes.first { $0.contains(world) }
        return (page != nil, page)
    }

    func penDown(_ sample: PenSample) -> Bool {
        let (writable, limits) = paper(at: sample.at)
        guard writable else { return false }
        glide = nil
        hand.cancel(view: &canvas.view)
        clamp()
        pen = Pen(sample, view: canvas.view, tool: ink.tool, color: ink.color, width: ink.width, limits: limits)
        noted(sample)
        return true
    }

    func penMove(_ samples: [PenSample], predicted next: [PenSample]) {
        for sample in samples {
            pen?.move(sample, view: canvas.view)
            noted(sample)
        }
        predicted = next
    }

    func penUp(_ sample: PenSample) {
        noted(sample)
        predicted = []
        guard let stroke = pen?.lift(sample, view: canvas.view) else { return }
        pen = nil
        canvas.ink.add(stroke)
    }

    private func noted(_ sample: PenSample) {
        lastPen = sample.time
        newest = max(newest ?? 0, sample.time)
        redraw()
    }

    private func sample(_ touch: UITouch) -> PenSample {
        let p = touch.preciseLocation(in: self)
        let pencil = touch.type == .pencil
        let expecting = !touch.estimatedPropertiesExpectingUpdates.isEmpty
        return PenSample(time: touch.timestamp, at: Point(Double(p.x), Double(p.y)),
                         pressure: pencil && touch.maximumPossibleForce > 0 ? Double(touch.force / touch.maximumPossibleForce) : 0,
                         altitude: pencil ? Double(touch.altitudeAngle) : .pi / 2,
                         update: expecting ? touch.estimationUpdateIndex?.intValue : nil)
    }

    private func samples(_ touch: UITouch, _ event: UIEvent?) -> [PenSample] {
        (event?.coalescedTouches(for: touch) ?? [touch]).map(sample)
    }

    // MARK: - 手指

    func fingerDown(_ id: Int, at p: Point) {
        glide = nil
        hand.down(id, at: p)
        redraw()
    }

    func fingersMoved(_ all: [(id: Int, at: Point)], time: Double) {
        hand.move(all, time: time, view: &canvas.view)
        clamp()
        redraw()
    }

    func fingerUp(_ id: Int, time: Double) {
        if let speed = hand.up(id, time: time) { glide = Glide(speed) }
        redraw()
    }

    // MARK: - 系统给的触摸

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        for touch in touches {
            let writes = touch.type == .pencil || (fingerWrites && !hand.active && pen == nil)
            if writes && penTouch == nil {
                let all = samples(touch, event)
                if penDown(all[0]) {
                    penTouch = touch
                    penMove(Array(all.dropFirst()), predicted: event?.predictedTouches(for: touch)?.map(sample) ?? [])
                    continue
                }
            }
            // 写着字、刚写完时碰到的是手掌
            guard pen == nil, touch.type == .pencil || touch.timestamp - lastPen > CanvasView.palmGrace else { continue }
            fingerDown(touch.hash, at: sample(touch).at)
        }
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        var fingers: [(id: Int, at: Point)] = []
        var time = 0.0
        for touch in touches {
            if touch === penTouch {
                penMove(samples(touch, event), predicted: event?.predictedTouches(for: touch)?.map(sample) ?? [])
            } else {
                fingers.append((touch.hash, sample(touch).at))
                time = max(time, touch.timestamp)
            }
        }
        if !fingers.isEmpty { fingersMoved(fingers, time: time) }
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        for touch in touches {
            if touch === penTouch {
                let all = samples(touch, event)
                penMove(Array(all.dropLast()), predicted: [])
                penUp(all[all.count - 1])
                penTouch = nil
            } else {
                fingerUp(touch.hash, time: touch.timestamp)
            }
        }
    }

    /// 系统中途收走触摸（通知横幅、手势）：写了的留着。
    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        NSLog("CanvasView.touchesCancelled 系统收走了 %d 个触摸", touches.count)
        touchesEnded(touches, with: event)
    }

    override func touchesEstimatedPropertiesUpdated(_ touches: Set<UITouch>) {
        for touch in touches {
            guard let number = touch.estimationUpdateIndex?.intValue, touch.maximumPossibleForce > 0 else { continue }
            pen?.update(number, pressure: Double(touch.force / touch.maximumPossibleForce), altitude: Double(touch.altitudeAngle))
        }
        redraw()
    }

    private func cancelTouches() {
        (pen, penTouch, predicted, newest, glide) = (nil, nil, [], nil, nil)
        hand = Gesture()
    }
}
