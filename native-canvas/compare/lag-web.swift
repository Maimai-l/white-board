// 在外壳用的 WKWebView 里打开现在的网页画布，匀速写三条横线，走外壳交给网页的那条路（evaluateJavaScript），
// 同时挪一个系统画的品红色竖条。动作和 App/Lag.swift 一样，改一边要改另一边。由 lag.sh 编译和启动。
import UIKit
import WebKit

final class Page: UIViewController, WKNavigationDelegate {
    private var web: WKWebView!
    private let marker = UIView()
    private var began: Double?
    private var last = -1
    private var writing = false

    override func viewDidLoad() {
        super.viewDidLoad()
        web = WKWebView(frame: view.bounds)
        web.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        web.navigationDelegate = self
        web.scrollView.contentInsetAdjustmentBehavior = .never
        view.addSubview(web)
        marker.backgroundColor = UIColor(red: 1, green: 0, blue: 1, alpha: 1)
        marker.isHidden = true
        view.addSubview(marker)
        web.load(URLRequest(url: URL(string: ProcessInfo.processInfo.environment["WB_URL"]!)!))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        let ready = """
            const until = async (find) => { while (!(await find())) await new Promise((ok) => setTimeout(ok, 100)); };
            await until(() => window.whiteboard?.net.joined);
            const app = window.whiteboard;
            const { boards } = await (await fetch("/api/boards")).json();
            await app.open(boards.find((board) => board.name.startsWith("写满笔迹")).id);
            await until(() => app.state.strokes.length >= 5000);
            // 上几次写的存在板上，写到它们下面去
            Object.assign(app.viewport, { x: 0, y: 400 - app.state.contentBounds().y1, scale: 1 });
            app.renderer.fullDirty = true;
            app.setTool({ tool: "pen", color: "#1c1c1e", width: 3 });
            app.input.setShell({ active: true, version: "lag", bridge: 1 });
            """
        webView.callAsyncJavaScript(ready, arguments: [:], in: nil, in: .page) { result in
            if case .failure(let error) = result { return NSLog("Lag 失败 %@", String(describing: (error as NSError).userInfo)) }
            CADisplayLink(target: self, selector: #selector(self.tick)).add(to: .main, forMode: .common)
        }
    }

    private func send(_ phase: String, _ x: Double, _ y: Double, _ time: Double) {
        let one = "{id:1,ph:'\(phase)',k:'real',t:\(time),x:\(x),y:\(y),f:2,fmax:4,alt:1,az:0,ui:null,est:[]}"
        web.evaluateJavaScript("whiteboard.input.receiveShell({samples:[\(one)],updates:[],pred:null})") { _, error in
            if let error = error { NSLog("Lag 失败 %@", String(describing: error)) }
        }
    }

    @objc private func tick(_ link: CADisplayLink) {
        let now = link.timestamp
        began = began ?? now + 3
        let at = now - began!, row = Int(at / 4), part = at.truncatingRemainder(dividingBy: 4)
        guard at >= 0 else { return }
        let rows = [500.0, 640.0, 780.0], x = 100 + min(part, 3) * 200
        marker.isHidden = !(row < rows.count && part < 3)
        if !marker.isHidden {
            marker.frame = CGRect(x: x - 2, y: rows[row] + 40, width: 4, height: 40)
            send(row == last ? "move" : "down", x, rows[row], now)
            (last, writing) = (row, true)
        } else if writing {
            send("up", 700, rows[last], now)
            writing = false
        }
        if row >= rows.count {
            NSLog("Lag 写完")
            link.invalidate()
        }
    }
}

@main final class App: UIResponder, UIApplicationDelegate {
    var window: UIWindow?

    func application(
        _ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = Page()
        window?.makeKeyAndVisible()
        return true
    }
}
