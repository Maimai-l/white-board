// 用 PencilKit 画一组笔迹，存成 PNG；再用模拟的 Pencil 触摸看它给每个点的粗细。
import PencilKit
import UIKit

let env = ProcessInfo.processInfo.environment
let out = env["OUT"]!
func say(_ s: String) { print("@@ " + s); fflush(stdout) }

struct Spec: Decodable {
    let name: String, ink: String, color: [CGFloat], width: CGFloat
    let strokes: [[[CGFloat]]]  // 每点 x y w h opacity force azimuth altitude
    let rect: [CGFloat]
    let dark: Bool?
    let under: [[[CGFloat]]]?  // 先用黑色钢笔画在下面的
    let over: [[[CGFloat]]]?  // 再用黑色钢笔画在上面的
    let hand: [[[CGFloat]]]?  // 当成 Pencil 的触摸写：每点 x y 力度（0～1）
}

func inkType(_ s: String) -> PKInk.InkType {
    if #available(iOS 17.0, *) {
        switch s {
        case "monoline": return .monoline
        case "fountainPen": return .fountainPen
        case "watercolor": return .watercolor
        case "crayon": return .crayon
        default: break
        }
    }
    return s == "marker" ? .marker : s == "pencil" ? .pencil : .pen
}
func color(_ c: [CGFloat]) -> UIColor { UIColor(red: c[0], green: c[1], blue: c[2], alpha: c.count > 3 ? c[3] : 1) }

final class FakeTouch: UITouch {
    var at = CGPoint.zero, was = CGPoint.zero, f: CGFloat = 1, az: CGFloat = 0.8, alt: CGFloat = 1.0
    var ph = UITouch.Phase.began, t: TimeInterval = 0, kind = UITouch.TouchType.pencil
    weak var host: UIView?
    override var phase: UITouch.Phase { ph }
    override var timestamp: TimeInterval { t }
    override var type: UITouch.TouchType { kind }
    override var force: CGFloat { f }
    override var maximumPossibleForce: CGFloat { 4.1666 }
    override var altitudeAngle: CGFloat { alt }
    override var tapCount: Int { 1 }
    override var majorRadius: CGFloat { 1 }
    override var view: UIView? { host }
    override var window: UIWindow? { host?.window }
    override var estimatedProperties: UITouch.Properties { [] }
    override var estimatedPropertiesExpectingUpdates: UITouch.Properties { [] }
    override var estimationUpdateIndex: NSNumber? { nil }
    override func azimuthAngle(in view: UIView?) -> CGFloat { az }
    override func azimuthUnitVector(in view: UIView?) -> CGVector { CGVector(dx: cos(az), dy: sin(az)) }
    override func location(in view: UIView?) -> CGPoint { host!.convert(at, to: view) }
    override func preciseLocation(in view: UIView?) -> CGPoint { host!.convert(at, to: view) }
    override func previousLocation(in view: UIView?) -> CGPoint { host!.convert(was, to: view) }
    override func precisePreviousLocation(in view: UIView?) -> CGPoint { host!.convert(was, to: view) }
}
final class FakeEvent: UIEvent {
    var touch: FakeTouch!
    override var type: UIEvent.EventType { .touches }
    override var timestamp: TimeInterval { touch.t }
    override var allTouches: Set<UITouch>? { [touch] }
    override func touches(for view: UIView) -> Set<UITouch>? { [touch] }
    override func touches(for window: UIWindow) -> Set<UITouch>? { [touch] }
    override func touches(for gesture: UIGestureRecognizer) -> Set<UITouch>? { [touch] }
    override func coalescedTouches(for t: UITouch) -> [UITouch]? { [touch] }
    override func predictedTouches(for t: UITouch) -> [UITouch]? { [] }
}

final class Main: UIViewController {
    let canvas = PKCanvasView()
    var kind = UITouch.TouchType.pencil
    override func viewDidLoad() {
        super.viewDidLoad()
        overrideUserInterfaceStyle = .light
        canvas.frame = view.bounds
        canvas.drawingPolicy = .anyInput
        view.addSubview(canvas)
    }
    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { Task { await self.run() } }
    }
    func save(_ image: UIImage, _ name: String) { try! image.pngData()!.write(to: URL(fileURLWithPath: "\(out)/\(name).png")) }

    func run() async {
        if let path = env["SPECS"] {
            let specs = try! JSONDecoder().decode([Spec].self, from: Data(contentsOf: URL(fileURLWithPath: path)))
            for s in specs where s.hand == nil { render(s) }
            for s in specs where s.hand != nil { await write(s) }
        }
        if env["PROBE"] != nil { await probe() }
        if env["TOUCH"] != nil { await touches() }
        say("OK")
    }
    func render(_ s: Spec) {
        func make(_ ink: PKInk, _ list: [[[CGFloat]]]) -> [PKStroke] {
            list.map { pts in
                let p = pts.enumerated().map { i, v in
                    PKStrokePoint(location: CGPoint(x: v[0], y: v[1]), timeOffset: Double(i) / 240, size: CGSize(width: v[2], height: v[3]),
                                  opacity: v[4], force: v[5], azimuth: v[6], altitude: v[7])
                }
                return PKStroke(ink: ink, path: PKStrokePath(controlPoints: p, creationDate: Date(timeIntervalSince1970: 0)), transform: .identity, mask: nil)
            }
        }
        let black = PKInk(.pen, color: .black)
        let strokes = make(black, s.under ?? []) + make(PKInk(inkType(s.ink), color: color(s.color)), s.strokes) + make(black, s.over ?? [])
        let drawing = PKDrawing(strokes: strokes)
        let r = CGRect(x: s.rect[0], y: s.rect[1], width: s.rect[2], height: s.rect[3])
        UITraitCollection(userInterfaceStyle: s.dark == true ? .dark : .light).performAsCurrent {
            save(drawing.image(from: r, scale: 4), s.name)
        }
        say("SPEC \(s.name) bounds \(drawing.bounds)")
    }

    /// 用默认粗细的钢笔写，每 1/120 秒一个采样。
    func write(_ s: Spec) async {
        let type = inkType(s.ink)
        canvas.tool = PKInkingTool(type, color: color(s.color), width: type.defaultWidth)
        canvas.drawing = PKDrawing()
        for points in s.hand! {
            await draw(points.count - 1, 1.0 / 120) { u in
                let v = points[Int((u * Double(points.count - 1)).rounded())]
                return (CGPoint(x: v[0] + 100, y: v[1] + 100), v[2] * 4.1666, 0.8, 1.0)
            }
        }
        let sizes = canvas.drawing.strokes.flatMap { stroke in stroke.path.map { $0.size.height } }
        say("HAND \(s.name) \(canvas.drawing.strokes.count) 笔 粗细 \(sizes.min() ?? 0)～\(sizes.max() ?? 0) 默认 \(type.defaultWidth)")
        let r = CGRect(x: s.rect[0] + 100, y: s.rect[1] + 100, width: s.rect[2], height: s.rect[3])
        save(canvas.drawing.image(from: r, scale: 8), s.name)
    }

    /// 走一条直线，力度、倾角、方向按 f 给。
    func draw(_ steps: Int, _ dt: Double, _ at: (Double) -> (CGPoint, CGFloat, CGFloat, CGFloat)) async {
        try? await Task.sleep(nanoseconds: 400_000_000) // 刚清空、刚换笔，等它换好
        let g = canvas.drawingGestureRecognizer
        let t = FakeTouch(), e = FakeEvent(); t.host = canvas; e.touch = t; t.kind = kind
        let start = ProcessInfo.processInfo.systemUptime
        for i in 0...steps {
            let (p, f, az, alt) = at(Double(i) / Double(steps))
            t.was = i == 0 ? p : t.at; t.at = p; t.f = f; t.az = az; t.alt = alt; t.t = start + Double(i) * dt
            t.ph = i == 0 ? .began : i == steps ? .ended : .moved
            if i == 0 { g.touchesBegan([t], with: e) } else if i == steps { g.touchesEnded([t], with: e) } else { g.touchesMoved([t], with: e) }
            try? await Task.sleep(nanoseconds: UInt64(dt * 1e9))
        }
        try? await Task.sleep(nanoseconds: 700_000_000)
    }
    func probe() async {
        func walk(_ v: UIView, _ d: Int) {
            say(String(repeating: "  ", count: d) + "\(type(of: v)) \(v.frame) \((v.gestureRecognizers ?? []).map { "\(type(of: $0))" })")
            for c in v.subviews { walk(c, d + 1) }
        }
        walk(canvas, 0)
        let g = canvas.drawingGestureRecognizer
        say("手势 \(type(of: g)) enabled \(g.isEnabled) types \(g.allowedTouchTypes) view \(String(describing: g.view.map { type(of: $0) }))")
        for kind in [UITouch.TouchType.pencil, .direct] {
            let t = FakeTouch(), e = FakeEvent(); t.host = canvas; e.touch = t; t.kind = kind
            t.at = CGPoint(x: 100, y: 100); t.was = t.at; t.t = ProcessInfo.processInfo.systemUptime
            g.touchesBegan([t], with: e); say("began \(g.state.rawValue)")
            for i in 1...20 {
                t.was = t.at; t.at.x += 8; t.ph = .moved; t.t += 1.0 / 60
                g.touchesMoved([t], with: e)
                try? await Task.sleep(nanoseconds: 16_000_000)
            }
            say("moved \(g.state.rawValue)")
            t.ph = .ended; g.touchesEnded([t], with: e); say("ended \(g.state.rawValue)")
            try? await Task.sleep(nanoseconds: 500_000_000)
            say("笔画 \(canvas.drawing.strokes.count)")
        }
    }
    func touches() async {
        var inks = ["pen", "marker", "pencil"]
        if #available(iOS 17.0, *) { inks += ["monoline", "fountainPen", "watercolor", "crayon"] }
        for name in inks {
            let type = inkType(name)
            say("INK \(name) default \(type.defaultWidth) range \(type.validWidthRange)")
            for width in [type.validWidthRange.lowerBound, type.defaultWidth, type.validWidthRange.upperBound] {
                canvas.tool = PKInkingTool(type, color: .black, width: width)
                canvas.drawing = PKDrawing()
                await draw(80, 1.0 / 120) { u in (CGPoint(x: 100 + 400 * u, y: 300), CGFloat(4.1666 * u), 0.8, 1.0) }
                report("force \(name) w=\(width)")
            }
            canvas.tool = PKInkingTool(type, color: .black, width: type.defaultWidth)
            canvas.drawing = PKDrawing()
            await draw(80, 1.0 / 120) { u in (CGPoint(x: 100 + 400 * u, y: 300), 1, 0.8, CGFloat(1.5 - 1.3 * u)) }
            report("tilt \(name)")
            canvas.drawing = PKDrawing()
            await draw(80, 1.0 / 120) { u in (CGPoint(x: 100 + 500 * u * u * u, y: 300), 1, 0.8, 1.0) }
            report("speed \(name)")
            canvas.drawing = PKDrawing()
            await draw(90, 1.0 / 120) { u in (CGPoint(x: 100 + 400 * u, y: 300), 1, CGFloat(2 * .pi * u), 0.7) }
            report("azimuth \(name)")
            kind = .direct
            canvas.drawing = PKDrawing()
            await draw(80, 1.0 / 120) { u in (CGPoint(x: 100 + 500 * u * u, y: 300), 0, 0, .pi / 2) }
            report("finger \(name)")
            kind = .pencil
        }
    }
    func report(_ title: String) {
        guard let s = canvas.drawing.strokes.first else { return say("\(title): 没有笔画") }
        let n = s.path.count
        say("\(title): \(n) 点")
        for i in stride(from: 0, to: n, by: max(1, n / 12)) {
            let p = s.path[i]
            say(String(format: "   x%.0f force %.3f size %.2fx%.2f op %.3f az %.2f alt %.2f", p.location.x, p.force, p.size.width, p.size.height, p.opacity, p.azimuth, p.altitude))
        }
        save(canvas.drawing.image(from: s.renderBounds.insetBy(dx: -4, dy: -4), scale: 4), title.replacingOccurrences(of: " ", with: "_"))
    }
}

final class App: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        window = UIWindow(frame: UIScreen.main.bounds)
        window!.rootViewController = Main()
        window!.makeKeyAndVisible()
        return true
    }
}
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(App.self))
