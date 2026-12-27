#if DEBUG
import WebKit

/// 在模拟器里检查用（tools/ipad_offline/check.sh）：页面打开之后跑一段脚本，结果打到标准输出。只在调试构建里有。
@MainActor
enum ShellCheck {
    private static var ran = false

    static func run(in webView: WKWebView) {
        let environment = ProcessInfo.processInfo.environment
        guard !ran, let encoded = environment["WB_JS"], let data = Data(base64Encoded: encoded) else { return }
        ran = true
        webView.callAsyncJavaScript(
            String(decoding: data, as: UTF8.self), arguments: ["step": environment["WB_STEP"] ?? ""], in: nil, in: .page
        ) { result in
            switch result {
            case let .success(value): say("OK \(value)")
            case let .failure(error):
                say("FAIL \((error as NSError).userInfo["WKJavaScriptExceptionMessage"] ?? error.localizedDescription)")
            }
        }
    }

    static func say(_ text: String) {
        print("@@ \(text.replacingOccurrences(of: "\n", with: " "))")
        fflush(stdout)
    }
}
#endif
