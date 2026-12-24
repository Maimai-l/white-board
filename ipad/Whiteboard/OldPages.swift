import UIKit
import WebKit

/// 搬家：第一次打开自己带页面的版本时，把以前网页存的东西从 ``http://<主机名>:<端口>`` 搬到 ``wbapp://<主机名>``
/// （docs/ipad-shell.md 13.5 节）。不用连着 Mac：空白页的地址写成旧的，就读得到旧地址下的库（tools/ipad_probe）。
///
/// 一个旧地址一个旧地址地搬，每个的先后是：没送到的操作接进这台 Mac 的文件（KeptFile，落了盘）→ 看过的白板和
/// 设置写进新的来源 → 全都写好了才删旧的。中间哪一步没了，下次从头再来一遍：操作按编号认，不会多。
///
/// 只搬白板的（move.js 的 ``whose``）：外壳也打开过别的手写服务，它们用同样的库名，那些原样留着。
///
/// 等太久就不等了，先打开页面。那之后没跑完的那一步可能才回来：不能再碰文件和旧的库，页面已经在用那个文件，它不知道
/// 后来接进去的，整份重写时就丢了。所以每次等完都看 ``over``。
@MainActor
final class OldPages: NSObject, WKNavigationDelegate {
    private static let doneKey = "moved.done"
    /// 从旧地址接进文件的操作编号
    private static let handedKey = "moved.handed"
    /// 其中网页后来说不要了的（``dropped``）：Mac 收到了
    private static let droppedKey = "moved.dropped"
    /// 这么多秒一步都没走完：不等了，先让用户写字，下次打开再搬
    private static let patience = 20

    private let host: PageHost
    private let old: WKWebView
    private let new: WKWebView
    private var loading: CheckedContinuation<Void, Error>?
    /// 这一步等了几秒。数着等，不看时钟：App 被系统挂起的时候不算
    private var waited = 0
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
            self.loaded(CancellationError())
            NSLog("白板外壳：搬家%@", why)
            self.old.removeFromSuperview()
            self.new.removeFromSuperview()
            done()
        }
        Task { @MainActor in
            var complete = true
            for page in self.pages() where !self.over {
                do {
                    try await self.move(page)
                } catch {
                    complete = false
                    NSLog("白板外壳：%@ 没搬成，下次打开再搬 %@", page.absoluteString, String(describing: error))
                }
            }
            if complete && !self.over {
                UserDefaults.standard.set(true, forKey: OldPages.doneKey)
                for key in [OldPages.handedKey, OldPages.droppedKey] { UserDefaults.standard.removeObject(forKey: key) }
            }
            finish(complete ? "好了" : "没有全部搬成")
        }
        Task { @MainActor in
            while !self.over {
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                self.waited += 1
                if self.waited > OldPages.patience { finish("超时") }
            }
        }
    }

    private func pages() -> [URL] {
        let library = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        let pages = PageAddress.oldPages(in: library.appendingPathComponent("WebKit"), saved: ShellSettings.savedMac())
        NSLog("白板外壳：以前用过的地址 %@", pages.map(\.absoluteString).joined(separator: " "))
        return pages
    }

    /// 网页不要了的几项里，有搬过来的就记下。在写文件的队列上调。
    nonisolated static func dropped(_ cids: [String]) {
        let defaults = UserDefaults.standard
        guard !cids.isEmpty, let handed = defaults.stringArray(forKey: handedKey) else { return }
        let gone = Set(handed).intersection(cids)
        if gone.isEmpty { return }
        defaults.set(Array(gone.union(defaults.stringArray(forKey: droppedKey) ?? [])), forKey: droppedKey)
    }

    /// 没送到的都接进文件。上次接过、没搬完就结束了的，这期间页面可能已经送到了：文件里没有、网页也明说过不要的，
    /// 不再接；文件里没有、又没说过的，是丢了，再接一次。返回之前确认每一项都有着落，之后才删得了旧的。
    private func hand(_ unsent: [[String: Any]], to library: String) throws -> Int {
        let cid = { (item: [String: Any]) in item["cid"] as? String ?? "" }
        let defaults = UserDefaults.standard
        let gone = Set(defaults.stringArray(forKey: OldPages.droppedKey) ?? [])
        let settled = try host.kept(library: library).union(gone)
        let fresh = unsent.filter { !settled.contains(cid($0)) }
        if fresh.isEmpty { return 0 }
        let handed = Set(defaults.stringArray(forKey: OldPages.handedKey) ?? []).union(fresh.map(cid))
        defaults.set(Array(handed), forKey: OldPages.handedKey)
        let line = try JSONSerialization.data(withJSONObject: ["put": fresh])
        try host.keepNow(String(decoding: line, as: UTF8.self), library: library)
        guard try host.kept(library: library).union(gone).isSuperset(of: unsent.map(cid)) else {
            throw URLError(.cannotWriteToFile)
        }
        return fresh.count
    }

    private func move(_ page: URL) async throws {
        try await load(old) { $0.loadHTMLString("<!DOCTYPE html>", baseURL: page) }
        let found = try await run(old, "look", [:])
        guard found["whiteboard"] as? Bool == true else {
            return NSLog("白板外壳：%@ 不是白板留下的，不搬也不删", page.absoluteString)
        }
        if found["legacy"] as? Bool == true { NSLog("白板外壳：%@ 有 1.0 版的库，没有搬，留着", page.absoluteString) }
        let unsent = found["unsent"] as? [[String: Any]] ?? []
        let keys = found["keys"] as? [String] ?? []
        let settings = found["settings"] as? [String: String] ?? [:]
        guard !unsent.isEmpty || !keys.isEmpty || !settings.isEmpty, let name = page.host else { return }
        let library = PageAddress.library(name)

        let fresh = try hand(unsent, to: library)
        stopForCheck("kept")

        try await load(new) { $0.load(URLRequest(url: URL(string: "\(PageAddress.scheme)://\(library)/_app/blank")!)) }
        for key in keys {
            var entry = try await run(old, "read", ["key": key])
            entry["key"] = key
            _ = try await run(new, "write", entry)
        }
        _ = try await run(new, "settle", ["settings": settings])
        // 删旧的之前就记下：删完再记，中间没了的话下次看旧地址是空的，搬过来的白板反而打不开
        if keys.contains(where: { $0.hasPrefix("board:") }) { ShellSettings.setOpened(library) }
        stopForCheck("written")
        _ = try await run(old, "clear", [:])
        stopForCheck("cleared")
        NSLog("白板外壳：%@ 搬好了，白板 %d 块，没送到的 %d 项", page.absoluteString, keys.count, fresh)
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

    /// 同上：``WB_SLOW_MOVE="look 25"`` 让这一步晚 25 秒才回来。
    private func slowForCheck(_ step: String) async throws {
        #if DEBUG
        let slow = ProcessInfo.processInfo.environment["WB_SLOW_MOVE"]?.split(separator: " ") ?? []
        guard slow.count == 2, slow[0] == step, let seconds = UInt64(slow[1]) else { return }
        try await Task.sleep(nanoseconds: seconds * 1_000_000_000)
        ShellCheck.say("LATE \(step)")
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
        try await slowForCheck(step)
        try goOn()
        let value = try JSONSerialization.jsonObject(with: Data(answer.utf8), options: .fragmentsAllowed)
        return value as? [String: Any] ?? [:]
    }

    private func load(_ view: WKWebView, _ start: (WKWebView) -> Void) async throws {
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            loading = done
            start(view)
        }
        try goOn()
    }

    /// 等完一步。已经不等了就到此为止，后面的都不做。
    private func goOn() throws {
        if over { throw CancellationError() }
        waited = 0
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
