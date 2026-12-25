// 模拟器里的一个 WKWebView（iPad 外壳用的就是它）：打开 WB_URL，跑 WB_JS（base64，可以 await），打印返回值。
// 由 check.sh 编译和启动；每行输出前面有 @@，和系统日志分得开。
import UIKit
import WebKit

let env = ProcessInfo.processInfo.environment

func say(_ text: String) {
    print("@@ " + text)
    fflush(stdout)
}

/// 页面走到一个界面时说一声（webkit.messageHandlers.shot），check.sh 看到就截一张图。
final class Shot: NSObject, WKScriptMessageHandler {
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        say("SHOT \(message.body)")
    }
}

final class Page: UIViewController, WKNavigationDelegate {
    private var web: WKWebView!

    override func viewDidLoad() {
        super.viewDidLoad()
        let setup = WKWebViewConfiguration()
        setup.userContentController.add(Shot(), name: "shot")
        web = WKWebView(frame: view.bounds, configuration: setup)
        web.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        web.navigationDelegate = self
        web.scrollView.contentInsetAdjustmentBehavior = .never
        view.addSubview(web)
        guard let text = env["WB_URL"], let url = URL(string: text) else { return say("FAIL 没有 WB_URL") }
        web.load(URLRequest(url: url))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let data = Data(base64Encoded: env["WB_JS"] ?? ""), let code = String(data: data, encoding: .utf8)
        else { return say("FAIL 读不出 WB_JS") }
        webView.callAsyncJavaScript(code, arguments: [:], in: nil, in: .page) { result in
            switch result {
            case .success(let value): say("OK \(value)")
            case .failure(let error): say("FAIL \((error as NSError).userInfo)")
            }
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        say("FAIL \(error)")
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        say("FAIL \(error)")
    }
}

final class App: UIResponder, UIApplicationDelegate {
    var window: UIWindow?

    func application(
        _ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = Page()
        window?.makeKeyAndVisible()
        say("iOS \(UIDevice.current.systemVersion) \(UIScreen.main.bounds.size)")
        return true
    }
}

UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(App.self))
