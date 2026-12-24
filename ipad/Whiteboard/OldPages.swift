import UIKit
import WebKit

/// 搬家：第一次打开自己带页面的版本时，把以前网页存的东西从 ``http://<主机名>:<端口>`` 搬到 ``wbapp://<主机名>``
/// （docs/ipad-shell.md 13.5 节）。不用连着 Mac：空白页的地址写成旧的，就读得到旧地址下的库（tools/ipad_probe）。
///
/// 一个旧地址一个旧地址地搬，每个的先后是：没送到的操作接进这台 Mac 的文件（KeptFile，落了盘）→ 看过的白板和
/// 设置写进新的来源 → 全都写好了才删旧的。中间哪一步没了，下次从头再来一遍：操作按编号认，不会多。
@MainActor
final class OldPages: NSObject, WKNavigationDelegate {
    private static let doneKey = "moved.done"
    private static let keptKey = "moved.kept"
    /// 这么久一步都没走完：不等了，先让用户写字，下次打开再搬
    private static let patience: TimeInterval = 20

    private let host: PageHost
    private let old: WKWebView
    private let new: WKWebView
    private var loading: CheckedContinuation<Void, Error>?
    private var steppedAt = Date()
    private var over = false

    static var needed: Bool { !UserDefaults.standard.bool(forKey: doneKey) }

    init(host: PageHost, in parent: UIView, configuration: () -> WKWebViewConfiguration) {
        self.host = host
        let tiny = CGRect(x: 0, y: 0, width: 1, height: 1)
        old = WKWebView(frame: tiny, configuration: configuration())
        new = WKWebView(frame: tiny, configuration: configuration())
        super.init()
        for view in [old, new] {
            view.navigationDelegate = self
            parent.insertSubview(view, at: 0) // 不在窗口里的网页，系统会把它停住
        }
    }

    /// 搬完、搬不成、等太久了，都调一次 ``done``。
    func move(done: @escaping () -> Void) {
        let finish = { [weak self] (why: String) in
            guard let self = self, !self.over else { return }
            self.over = true
            NSLog("白板外壳：搬家%@", why)
            self.old.removeFromSuperview()
            self.new.removeFromSuperview()
            done()
        }
        Task { @MainActor in
            var complete = true
            for page in await self.pages() where !self.over {
                do {
                    try await self.move(page)
                } catch {
                    complete = false
                    NSLog("白板外壳：%@ 没搬成，下次打开再搬 %@", page.absoluteString, String(describing: error))
                }
            }
            if complete && !self.over { UserDefaults.standard.set(true, forKey: OldPages.doneKey) }
            finish(complete ? "好了" : "没有全部搬成")
        }
        Task { @MainActor in
            while !self.over {
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                if Date().timeIntervalSince(self.steppedAt) > OldPages.patience { finish("超时") }
            }
        }
    }

    private func pages() async -> [URL] {
        let records = await WKWebsiteDataStore.default().dataRecords(
            ofTypes: [WKWebsiteDataTypeIndexedDBDatabases, WKWebsiteDataTypeLocalStorage]
        )
        let hosts = records.map { $0.displayName }
        NSLog("白板外壳：网页存过东西的主机 %@", hosts.joined(separator: "、"))
        return PageAddress.oldPages(hosts: hosts, saved: ShellSettings.savedMac())
    }

    /// ``keptKey``：旧地址 → 已经接进文件的操作编号
    private func move(_ page: URL) async throws {
        try await load(old) { $0.loadHTMLString("<!DOCTYPE html>", baseURL: page) }
        let found = try await run(old, "look", [:])
        let unsent = found["unsent"] as? [[String: Any]] ?? []
        let keys = found["keys"] as? [String] ?? []
        let settings = found["settings"] as? [String: String] ?? [:]
        guard !unsent.isEmpty || !keys.isEmpty || !settings.isEmpty, let name = page.host else { return }
        let library = PageAddress.library(name)

        // 上次接进文件之后、删旧的之前没了，这期间页面可能已经送到了：接过的不再接
        var moved = UserDefaults.standard.dictionary(forKey: OldPages.keptKey) as? [String: [String]] ?? [:]
        let before = Set(moved[page.absoluteString] ?? [])
        let fresh = unsent.filter { !before.contains($0["cid"] as? String ?? "") }
        if !fresh.isEmpty {
            let line = try JSONSerialization.data(withJSONObject: ["put": fresh])
            try host.keepNow(String(decoding: line, as: UTF8.self), library: library)
            moved[page.absoluteString] = Array(before) + fresh.compactMap { $0["cid"] as? String }
            UserDefaults.standard.set(moved, forKey: OldPages.keptKey)
        }
        stopForCheck("kept")

        try await load(new) { $0.load(URLRequest(url: URL(string: "\(PageAddress.scheme)://\(library)/_app/blank")!)) }
        for key in keys {
            guard !over else { throw CancellationError() }
            var entry = try await run(old, "read", ["key": key])
            entry["key"] = key
            _ = try await run(new, "write", entry)
        }
        _ = try await run(new, "settle", ["settings": settings])
        guard !over else { throw CancellationError() }
        // 删旧的之前就记下：删完再记，中间没了的话下次看旧地址是空的，搬过来的白板反而打不开
        if keys.contains(where: { $0.hasPrefix("board:") }) { ShellSettings.setOpened(library) }
        stopForCheck("written")
        _ = try await run(old, "clear", [:])
        stopForCheck("cleared")
        NSLog("白板外壳：%@ 搬好了，白板 %d 块，没送到的 %d 项", page.absoluteString, keys.count, fresh.count)
    }

    /// 在模拟器里检查用：走到这一步就当 App 被结束了（tools/ipad_offline/check.sh）。正式构建里什么都不做。
    private func stopForCheck(_ point: String) {
        #if DEBUG
        if ProcessInfo.processInfo.environment["WB_STOP_MOVE"] == point {
            ShellCheck.say("STOPPED \(point)")
            exit(9)
        }
        #endif
    }

    // MARK: - 在空白页里跑 move.js

    private func run(_ view: WKWebView, _ step: String, _ input: [String: Any]) async throws -> [String: Any] {
        guard let url = Bundle.main.url(forResource: "move", withExtension: "js") else { throw URLError(.fileDoesNotExist) }
        let script = try String(contentsOf: url, encoding: .utf8)
        let text = String(decoding: try JSONSerialization.data(withJSONObject: input), as: UTF8.self)
        let answer: String = try await withCheckedThrowingContinuation { done in
            view.callAsyncJavaScript(script, arguments: ["step": step, "input": text], in: nil, in: .page) { result in
                switch result {
                case let .success(value): done.resume(returning: value as? String ?? "null")
                case let .failure(error): done.resume(throwing: error)
                }
            }
        }
        steppedAt = Date()
        let value = try JSONSerialization.jsonObject(with: Data(answer.utf8), options: .fragmentsAllowed)
        return value as? [String: Any] ?? [:]
    }

    private func load(_ view: WKWebView, _ start: (WKWebView) -> Void) async throws {
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            loading = done
            start(view)
        }
        steppedAt = Date()
    }

    private func loaded(_ error: Error?) {
        let done = loading
        loading = nil
        if let error = error { done?.resume(throwing: error) } else { done?.resume() }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { loaded(nil) }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { loaded(error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loaded(error)
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { loaded(URLError(.unknown)) }
}
