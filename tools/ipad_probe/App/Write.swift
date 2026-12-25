// 写字页：真的 Pencil 或者「自动画」的采样送进页面，量到画出来那一帧的时间。
import UIKit
import WebKit

final class Write: UIViewController, WKScriptMessageHandler {
    private let origin: String
    private let loopback: Loopback
    private let report: (String, String) -> Void
    private let tracker = PencilTracker()
    private let estimates = EstimateRecognizer(target: nil, action: nil)
    private let hint = UILabel()
    private var web: Web!
    private var ready = false
    private var alone = false

    init(origin: String, loopback: Loopback, report: @escaping (String, String) -> Void) {
        (self.origin, self.loopback, self.report) = (origin, loopback, report)
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        web = Web(in: view, handler: (self, "whiteboard"))
        web.view.scrollView.isScrollEnabled = false
        web.view.scrollView.contentInsetAdjustmentBehavior = .never
        web.view.frame = view.bounds
        web.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        tracker.view = web.view
        tracker.sink = { [weak self] json in
            guard let self = self, !self.alone else { return }
            self.send(json)
        }
        estimates.onUpdate = { [weak self] in self?.tracker.estimatesUpdated($0) }
        view.addGestureRecognizer(estimates)

        let back = UIButton(configuration: .filled(), primaryAction: UIAction(title: "写完返回") { [weak self] _ in self?.finish() })
        let auto = UIButton(configuration: .gray(), primaryAction: UIAction(title: "自动画 6 秒") { [weak self] _ in
            Task { await self?.drawAlone() }
        })
        hint.text = "正在载入…"
        let bar = UIStackView(arrangedSubviews: [back, auto, hint])
        bar.spacing = 16
        bar.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(bar)
        bar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 8).isActive = true
        bar.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 16).isActive = true
        Task { await open() }
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        (view.window as? ShellWindow)?.tracker = tracker
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        (view.window as? ShellWindow)?.tracker = nil
    }

    private func open() async {
        do {
            if origin == loopbackOrigin { try await loopback.start() }
            try await web.open(origin + "/write.html")
            // didFinish 可能比模块跑完早（iOS 15.5 上每次都是）
            _ = try await web.run("""
            for (let i = 0; !window.probeClock && i < 100; i++) await new Promise((next) => setTimeout(next, 50));
            if (!window.probeClock) throw new Error(`写字页没起来：${probeErrors.join() || "没有报错"}`);
            return "";
            """)
            // 页面的时钟和触摸的时钟（开机以来的秒数）差多少：问 30 次，取来回最快的那次
            var best = (trip: Double.infinity, offset: 0.0)
            for _ in 0..<30 {
                let sent = CACurrentMediaTime() * 1000
                let page = Double(try await web.run("return String(probeClock())")) ?? .nan
                let back = CACurrentMediaTime() * 1000
                if back - sent < best.trip { best = (back - sent, (sent + back) / 2 - page) }
            }
            guard best.offset.isFinite else { throw Failure("对不上时钟") }
            _ = try await web.run("probeOffset(value); return ''", ["value": best.offset])
            hint.text = String(format: "用 Pencil 写三行字，再点写完返回（时钟误差不到 %.0f 毫秒）", (best.trip / 2 + 1).rounded(.up))
            ready = true
        } catch {
            hint.text = "载入失败，\(error.localizedDescription)"
            report("手写", "载入失败，\(error.localizedDescription)")
        }
    }

    /// 手写板来握手：照正式外壳的格式回答。
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard (message.body as? [String: Any])?["type"] as? String == "hello" else { return }
        web.view.evaluateJavaScript("window.whiteboardShell.hello({shellVersion: 'probe', bridge: \(PencilTracker.bridge), active: true})")
    }

    private func send(_ json: String) {
        web.view.evaluateJavaScript("window.whiteboardShell && window.whiteboardShell.receive(\(json))") { [weak self] _, error in
            if let error = error { self?.hint.text = "送不进页面，\(error.localizedDescription)" }
        }
    }

    private func finish() {
        Task {
            await summarize("手写")
            if origin == loopbackOrigin { await loopback.stop() }
            dismiss(animated: false)
        }
    }

    private func summarize(_ kind: String) async {
        do { report(kind, try await web.run("const text = probeSummary(); probeReset(); return text;")) } catch {
            report(kind, "失败，\(error.localizedDescription)")
        }
    }

    // MARK: 自动画：每帧送一批 240 赫兹的采样，两种打开方式的动作完全一样

    private var link: CADisplayLink?
    private var began = 0.0
    private var sentUntil = 0.0

    func drawAlone() async {
        while !ready {
            if hint.text?.hasPrefix("载入失败") == true { return }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        alone = true
        _ = try? await web.run("probeReset(); return ''")
        began = CACurrentMediaTime()
        sentUntil = began
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.preferredFrameRateRange = CAFrameRateRange(minimum: 60, maximum: 120, preferred: 120)
        link.add(to: .main, forMode: .common)
        self.link = link
        try? await Task.sleep(nanoseconds: 6_300_000_000)
        link.invalidate()
        await summarize("自动画")
        alone = false
        hint.text = "自动画完了，再用 Pencil 写三行字"
    }

    @objc private func tick() {
        let time = CACurrentMediaTime()
        var samples: [[String: Any]] = []
        while sentUntil + 1.0 / 240 <= time {
            sentUntil += 1.0 / 240
            // 每 0.6 秒一笔，写 0.5 秒停 0.1 秒
            let index = Int(((sentUntil - began) * 240).rounded()), step = index % 144
            guard index <= 1440, step <= 120 else { continue }
            samples.append(sample(index, step, sentUntil, step == 0 ? "down" : step == 120 ? "up" : "move"))
        }
        guard let last = samples.last, let step = last["step"] as? Int else { return }
        let index = Int(((sentUntil - began) * 240).rounded())
        let predicted = step < 116 ? ["id": last["id"]!, "samples": (1...4).map { sample(index + $0, step + $0, sentUntil + Double($0) / 240, "move") }] : NSNull() as Any
        let batch: [String: Any] = ["bridge": PencilTracker.bridge, "samples": samples, "pred": predicted, "updates": []]
        guard let data = try? JSONSerialization.data(withJSONObject: batch) else { hint.text = "采样编不成 JSON"; return }
        send(String(decoding: data, as: UTF8.self))
    }

    private func sample(_ index: Int, _ step: Int, _ time: Double, _ phase: String) -> [String: Any] {
        let stroke = index / 144, along = Double(step) / 120
        return [
            "id": 1000 + stroke, "ph": phase, "k": "real", "est": [String](), "ui": NSNull(), "step": step, "t": time,
            "x": 80 + Double(stroke % 5) * 130 + along * 100,
            "y": 220 + Double(stroke / 5) * 160 + sin(along * 14) * 45,
            "f": 0.4 + 0.3 * sin(along * 6), "fmax": 4.1667, "alt": 0.9, "az": 0.5,
        ]
    }
}
