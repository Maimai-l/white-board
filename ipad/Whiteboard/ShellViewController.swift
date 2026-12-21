import QuartzCore
import UIKit
import WebKit

/// 外壳的全部界面：一个铺满屏幕的 WKWebView，上面按需盖一层状态页。
///
/// 外壳只提供输入和平台服务，不包含白板逻辑（docs/ipad-shell.md 1.2 节）：笔迹、
/// 同步、橡皮、界面都在 Mac 提供的网页里，Mac 端更新之后 iPad 下次打开就是新代码。
final class ShellViewController: UIViewController, WKNavigationDelegate, WKUIDelegate,
    WKDownloadDelegate, WKScriptMessageHandler, UIScribbleInteractionDelegate
{
    private var webView: WKWebView!
    private let status = StatusView()
    /// Pencil 采样，由窗口的 sendEvent 送进来（见 PencilCapture.swift）
    let tracker = PencilTracker()
    private let estimates = EstimateRecognizer(target: nil, action: nil)
    private let discovery = MacDiscovery()
    private let updates = UpdateChecker()

    /// 正在加载或已经加载的那台 Mac。
    private var current: MacAddress?
    /// 这次加载用的是本机保存的地址：失败时自动转去 Bonjour 查找，而不是报错。
    private var fromSaved = false
    private var loaded = false
    /// 网页握手成功、接口版本对得上：此后才发送采样。
    private var bridgeActive = false
    private var warnedIncompatible = false

    private var found: [MacAddress] = []
    private var listing = false
    /// 这次查找是用户在页面里主动要求换一台：只有一台也要列出来，并且可以取消。
    private var switching = false
    /// 正在下载的导出文件，下载完了交给分享面板。
    private var downloads: [WKDownload: URL] = [:]
    private var searchTimeout: DispatchWorkItem?
    private var settle: DispatchWorkItem?

    private var evalStats = EvalStats()

    // MARK: - 视图

    override func loadView() {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.add(WeakScriptHandler(self), name: "whiteboard")
        configuration.dataDetectorTypes = []
        configuration.allowsInlineMediaPlayback = true

        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        // 长按菜单与链接预览
        webView.allowsLinkPreview = false
        webView.allowsBackForwardNavigationGestures = false
        // 页面不滚动、不缩放，坐标原点就是 WKWebView 的左上角：
        // preciseLocation(in: webView) 与网页的 clientX / clientY 数值相同
        let scroll = webView.scrollView
        scroll.isScrollEnabled = false
        scroll.bounces = false
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 1
        scroll.contentInsetAdjustmentBehavior = .never
        // 随手写（Scribble）：Pencil 在可编辑区域书写会被识别成文字输入
        webView.addInteraction(UIScribbleInteraction(delegate: self))
        if #available(iOS 16.4, *) {
            webView.isInspectable = true
        }

        tracker.view = webView
        tracker.sink = { [weak self] json in
            self?.send(json)
        }
        estimates.onUpdate = { [weak self] touches in
            self?.tracker.estimatesUpdated(touches)
        }

        let root = UIView()
        // 挂在 WKWebView 外面：挂在它里面的识别器会被网页的 preventDefault 连带弄失败
        root.addGestureRecognizer(estimates)
        root.backgroundColor = .systemBackground
        webView.frame = root.bounds
        webView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        root.addSubview(webView)
        status.frame = root.bounds
        status.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        root.addSubview(status)
        status.isHidden = true
        view = root
        self.webView = webView
    }

    override var prefersStatusBarHidden: Bool { true }
    override var prefersHomeIndicatorAutoHidden: Bool { true }
    // 屏幕边缘的系统手势（下拉通知中心、上滑回主屏）要先拉一下才生效，写到边上不会被抢走
    override var preferredScreenEdgesDeferringSystemGestures: UIRectEdge { .all }

    // MARK: - 连接（docs/ipad-shell.md 4.1 节）

    /// 启动之后还什么都没做（例如由一条认不出的链接启动）：照常启动。
    func startIfIdle() {
        if current == nil && discovery.onChange == nil {
            start()
        }
    }

    /// 启动：有保存的地址就直接加载，否则用 Bonjour 查找。
    func start() {
        loadViewIfNeeded()
        ShellSettings.publishVersion()
        if ShellSettings.takeRediscover() {
            ShellSettings.forget()
        }
        // 保存的服务不是「设置」里要的那个来源时，重新查找
        if let saved = ShellSettings.savedMac(), ShellSettings.accepts(saved) {
            connect(to: saved, saved: true)
        } else {
            startDiscovery()
        }
    }

    /// 忘掉当前的服务并重新查找，例如「设置」里的来源改了，或者由 ``whiteboard-shell://open`` 打开。
    func rediscover() {
        loadViewIfNeeded()
        ShellSettings.forget()
        startDiscovery()
    }

    /// 回到前台：检查「设置」里的「重新查找 Mac」，以及外壳有没有更新。
    func didEnterForeground() {
        guard isViewLoaded else { return }
        if ShellSettings.takeRediscover() {
            ShellSettings.forget()
            startDiscovery()
            return
        }
        if let mac = current, !ShellSettings.accepts(mac) {
            rediscover()
            return
        }
        if loaded, let mac = current {
            checkUpdate(mac)
        }
    }

    func connect(to mac: MacAddress, saved: Bool = false) {
        loadViewIfNeeded()
        stopDiscovery()
        current = mac
        fromSaved = saved
        loaded = false
        bridgeActive = false
        status.showConnecting(mac)
        webView.load(URLRequest(url: mac.pageURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8))
    }

    func startDiscovery(switching: Bool = false) {
        loadViewIfNeeded()
        stopDiscovery()
        found = []
        listing = false
        self.switching = switching
        status.showSearching()
        discovery.onChange = { [weak self] macs in
            self?.discovered(macs)
        }
        discovery.start()
        let timeout = DispatchWorkItem { [weak self] in
            guard let self = self, self.candidates().isEmpty else { return }
            if self.found.isEmpty {
                self.status.showNotFound(retry: { [weak self] in self?.startDiscovery() })
            } else {
                // 没有「设置」里要的那个来源：把找到的服务都列出来，让用户自己选
                self.showList()
            }
        }
        searchTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 5, execute: timeout)
    }

    private func stopDiscovery() {
        discovery.stop()
        discovery.onChange = nil
        searchTimeout?.cancel()
        searchTimeout = nil
        settle?.cancel()
        settle = nil
    }

    /// 找到的服务里符合「设置」中来源的那些；没设来源时就是全部。
    private func candidates() -> [MacAddress] {
        found.filter(ShellSettings.accepts)
    }

    /// 找到一台就直接连；多台就列出来让用户点选。第一台出现之后稍等一下，
    /// 看还有没有别的服务跟着出现，免得有两台时直接连上了先报到的那一台。
    private func discovered(_ macs: [MacAddress]) {
        found = macs
        if macs.isEmpty {
            return
        }
        let matches = candidates()
        if listing {
            showList()
            return
        }
        if matches.isEmpty {
            return
        }
        if switching || matches.count > 1 {
            showList()
            return
        }
        if settle == nil {
            let work = DispatchWorkItem { [weak self] in
                guard let self = self else { return }
                self.settle = nil
                let matches = self.candidates()
                if matches.count == 1 && !self.switching {
                    self.connect(to: matches[0])
                } else if !matches.isEmpty {
                    self.showList()
                }
            }
            settle = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 1, execute: work)
        }
    }

    private func showList() {
        listing = true
        settle?.cancel()
        settle = nil
        // 换一台的时候页面还开着，不选也能退回去；第一次连接时没有可退的地方
        let cancel: (() -> Void)? = (switching && loaded) ? { [weak self] in
            guard let self = self else { return }
            self.stopDiscovery()
            self.switching = false
            self.status.isHidden = true
        } : nil
        // 有符合来源的就只列它们，一个都没有时列出全部
        let matches = candidates()
        status.showList(
            matches.isEmpty ? found : matches,
            onPick: { [weak self] mac in
                self?.switching = false
                self?.connect(to: mac)
            },
            cancel: cancel
        )
    }

    // MARK: - 页面加载

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        // 新页面要重新握手，握手之前不发采样
        bridgeActive = false
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let mac = current else { return }
        loaded = true
        fromSaved = false
        ShellSettings.save(mac)
        status.isHidden = true
        checkUpdate(mac)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    private func failed(_ error: Error) {
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
            return
        }
        loaded = false
        // 保存的地址连不上（例如 Mac 的端口因为被占用而顺延了）：转去 Bonjour 查找
        if fromSaved {
            fromSaved = false
            startDiscovery()
            return
        }
        status.showError(
            error.localizedDescription,
            retry: { [weak self] in
                guard let self = self, let mac = self.current else { return }
                self.connect(to: mac)
            },
            rediscover: { [weak self] in
                self?.startDiscovery()
            }
        )
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        bridgeActive = false
        webView.reload()
    }

    /// 页面里点到非 http 的链接（例如安装页）交给系统打开。
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url, let scheme = url.scheme?.lowercased() else {
            decisionHandler(.allow)
            return
        }
        // 导出：网页点的是一个带 download 的链接。WKWebView 默认会当成导航，整页跳走，
        // 页面上的白板和 WebSocket 都没了（界面上看到的就是一句连接断开）。
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }
        if ["http", "https", "about", "blob", "data"].contains(scheme) {
            decisionHandler(.allow)
            return
        }
        UIApplication.shared.open(url)
        decisionHandler(.cancel)
    }

    /// 服务端标了 attachment 的（例如文档板导出）同样当下载处理，不占着页面。
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disposition = http.value(forHTTPHeaderField: "Content-Disposition"),
           disposition.lowercased().contains("attachment")
        {
            decisionHandler(.download)
            return
        }
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    // MARK: - 导出（下载到临时目录，再交给分享面板）

    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void
    ) {
        // 每次下载单独一个临时目录：同名文件不会互相覆盖，分享面板里看到的也是原文件名
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("export-\(UUID().uuidString)")
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        } catch {
            NSLog("白板外壳：建导出目录失败 %@", error.localizedDescription)
            completionHandler(nil)
            return
        }
        let name = suggestedFilename.isEmpty ? "whiteboard" : suggestedFilename
        let url = dir.appendingPathComponent(name)
        downloads[download] = url
        completionHandler(url)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let url = downloads.removeValue(forKey: download) else { return }
        share(url)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloads.removeValue(forKey: download)
        // 界面上只说导出失败（docs/ui-text.md），原因进日志
        NSLog("白板外壳：下载导出文件失败 %@", error.localizedDescription)
        present(alert(title: "导出失败", message: nil), animated: true)
    }

    /// 导出的文件交给系统的分享面板：存到「文件」、发出去，或者存进相册。
    private func share(_ url: URL) {
        let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        // iPad 上这个面板是气泡，必须给一个锚点，否则直接崩
        sheet.popoverPresentationController?.sourceView = view
        sheet.popoverPresentationController?.sourceRect = CGRect(
            x: view.bounds.midX, y: view.bounds.minY + 12, width: 1, height: 1
        )
        sheet.popoverPresentationController?.permittedArrowDirections = .up
        present(sheet, animated: true)
    }

    /// ``window.open``（例如「前往 Release 页面」）：交给 Safari。
    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url {
            UIApplication.shared.open(url)
        }
        return nil
    }

    // MARK: - 与网页的接口（docs/ipad-shell.md 第 5、6 节）

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any] else { return }
        // 页面上的「换一台 Mac」：重新查找，这次即便只有一台也列出来让用户确认
        if body["type"] as? String == "rediscover" {
            startDiscovery(switching: true)
            return
        }
        // 页面说正在 / 不再编辑文字框：只在编辑时让随手写接手（用户 2026-12-17：平时写字左下角冒出「字」）
        if let type = body["type"] as? String, type == "scribbleOn" || type == "scribbleOff" {
            setScribble(enabled: type == "scribbleOn")
            return
        }
        guard body["type"] as? String == "hello" else { return }
        let range = (body["bridge"] as? [NSNumber])?.map { $0.intValue } ?? []
        let bridge = PencilTracker.bridge
        let supported = range.count == 2 && range[0] <= bridge && bridge <= range[1]
        bridgeActive = supported
        let reply: [String: Any] = ["shellVersion": ShellVersion.current, "bridge": bridge, "active": supported]
        if let data = try? JSONSerialization.data(withJSONObject: reply),
           let json = String(data: data, encoding: .utf8)
        {
            webView.evaluateJavaScript("window.whiteboardShell && window.whiteboardShell.hello(\(json))")
        }
        if !supported {
            warnIncompatible()
        }
    }

    private func send(_ json: String) {
        guard bridgeActive else { return }
        let started = CACurrentMediaTime()
        webView.evaluateJavaScript("window.whiteboardShell && window.whiteboardShell.receive(\(json))") { [weak self] _, _ in
            // 文档 12 节 Q3：每次调用的耗时。在 Mac 的「控制台」App 里看这台 iPad 的日志
            self?.evalStats.note((CACurrentMediaTime() - started) * 1000)
        }
    }

    private func warnIncompatible() {
        guard !warnedIncompatible else { return }
        warnedIncompatible = true
        present(
            alert(title: "外壳需要更新", message: "更新之前 Pencil 按 Safari 的方式输入"),
            animated: true
        )
        if let mac = current {
            checkUpdate(mac)
        }
    }

    // MARK: - 更新（docs/ipad-shell.md 8.3 节）

    private func checkUpdate(_ mac: MacAddress) {
        updates.check(mac) { [weak self] version, build in
            self?.install(version, build: build, from: mac)
        }
    }

    /// Mac 带着新外壳：不问，直接交给 TrollStore 装。只在页面载入完、回到前台时走到这里，
    /// 不会在写字中途切走。同一份构建第二次走到这里，说明上次没装上：改成提示并说明。
    private func install(_ version: String, build: String?, from mac: MacAddress) {
        let target = build ?? version
        if AutoUpdate.alreadyTried(target) {
            NSLog("白板外壳：自动更新到 %@ 没有装上，改为提示", target)
            offerUpdate(version, from: mac, retry: true)
            return
        }
        AutoUpdate.markTried(target)
        NSLog("白板外壳：自动更新到 %@（当前 %@）", target, ShellVersion.build)
        openInstaller(mac)
    }

    /// 打开 TrollStore 的安装链接；打不开时说明要在 TrollStore 里打开 URL Scheme。
    private func openInstaller(_ mac: MacAddress) {
        UIApplication.shared.open(mac.installURL) { [weak self] opened in
            guard !opened else { return }
            NSLog("白板外壳：打不开 TrollStore 的安装链接")
            guard let self = self, self.presentedViewController == nil else { return }
            let failed = self.alert(
                title: "无法打开 TrollStore",
                message: "在 TrollStore 的设置中打开 URL Scheme，外壳下次回到前台时会再更新。"
            )
            self.present(failed, animated: true)
            // 打不开就算没试过：用户打开 URL Scheme 之后回到外壳，直接再装
            AutoUpdate.markTried("")
        }
    }

    private func offerUpdate(_ version: String, from mac: MacAddress, retry: Bool) {
        guard presentedViewController == nil else { return }
        // alpha 之间版本号相同，只是外壳的源码变了：不说「更新到 1.3.0」这种和自己一样的版本号
        let title = ShellVersion.isNewer(version, than: ShellVersion.current) ? "可以更新到 \(version)" : "外壳有新版本"
        let message = retry ? "上次自动更新没有装上。点「更新」再装一次，TrollStore 里有报错的话发回截图。" : nil
        let dialog = UIAlertController(title: title, message: message, preferredStyle: .alert)
        dialog.addAction(UIAlertAction(title: "以后再说", style: .cancel) { [weak self] _ in
            self?.updates.decline()
        })
        dialog.addAction(UIAlertAction(title: "更新", style: .default) { [weak self] _ in
            // 交给 TrollStore 下载并安装，需要在 TrollStore 的设置里打开 URL Scheme
            self?.openInstaller(mac)
        })
        present(dialog, animated: true)
    }

    private func alert(title: String, message: String?) -> UIAlertController {
        let dialog = UIAlertController(title: title, message: message, preferredStyle: .alert)
        dialog.addAction(UIAlertAction(title: "好", style: .default))
        return dialog
    }

    // MARK: - Scribble

    func scribbleInteraction(_ interaction: UIScribbleInteraction, shouldBeginAt location: CGPoint) -> Bool {
        false
    }

    /// 网页里的随手写由 WebKit 自己在 WKContentView 上挂的 UIIndirectScribbleInteraction 处理，上面那个挂在
    /// webView 上的拦不住它。没在编辑文字框时把它摘下来，编辑时再挂回去。
    private var parkedScribble: [UIInteraction] = []

    private func setScribble(enabled: Bool) {
        guard let content = webView.scrollView.subviews.first(where: {
            String(describing: type(of: $0)).hasPrefix("WKContentView")
        }) else {
            NSLog("白板外壳：找不到 WKContentView，随手写开关不起作用")
            return
        }
        if enabled {
            for interaction in parkedScribble {
                content.addInteraction(interaction)
            }
            parkedScribble = []
        } else {
            // UIIndirectScribbleInteraction 在 Swift 里是泛型，不能直接 `is`：按类名认
            let scribble = content.interactions.filter {
                String(describing: type(of: $0)).hasPrefix("UIIndirectScribbleInteraction")
            }
            if scribble.isEmpty && parkedScribble.isEmpty {
                NSLog("白板外壳：WKContentView 上没有 UIIndirectScribbleInteraction，随手写开关不起作用")
            }
            for interaction in scribble {
                content.removeInteraction(interaction)
            }
            parkedScribble.append(contentsOf: scribble)
        }
    }
}

/// WKUserContentController 会强引用消息处理者，中间隔一层弱引用，免得视图控制器永远释放不掉。
@MainActor
final class WeakScriptHandler: NSObject, WKScriptMessageHandler {
    private weak var target: WKScriptMessageHandler?

    init(_ target: WKScriptMessageHandler) {
        self.target = target
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(userContentController, didReceive: message)
    }
}

/// evaluateJavaScript 的耗时统计，每 5 秒写一行日志。
struct EvalStats {
    private var count = 0
    private var total = 0.0
    private var worst = 0.0
    private var since = CACurrentMediaTime()

    mutating func note(_ ms: Double) {
        count += 1
        total += ms
        worst = max(worst, ms)
        let now = CACurrentMediaTime()
        if now - since >= 5 {
            NSLog("白板外壳：evaluateJavaScript %d 次，平均 %.2f ms，最长 %.2f ms", count, total / Double(count), worst)
            count = 0
            total = 0
            worst = 0
            since = now
        }
    }
}
