import QuartzCore
import UIKit
import WebKit

/// 外壳的全部界面：一个铺满屏幕的 WKWebView，上面按需盖一层状态页。
///
/// 外壳只提供输入和平台服务，不包含白板逻辑（docs/ipad-shell.md 1.2 节）：笔迹、
/// 同步、橡皮、界面都在网页里。白板的网页由外壳自己带着（PageHost，第 13 节），Mac 不在也打得开；
/// 别的服务和应用的网页照旧从 Mac 载入。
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

    private let reach = ReachabilityProbe()
    /// 没连过的 Mac，先敲门再开自己带的页面
    private let knock = ReachabilityProbe()

    /// 自己带的页面（docs/ipad-shell.md 第 13 节）
    private let host = PageHost()
    private var moving: OldPages?
    /// 搬家每次启动只试一次：没搬成的下次启动再搬
    private var triedMoving = false
    /// 开着页面、连不上 Mac 时另外找着：它可能换了端口
    private let relocation = MacDiscovery()
    private let home = HomeProbe()
    /// 这次启动还没问过 Mac 有没有设 iPad 首页
    private var askHome = true
    /// 第几次载入：晚到的敲门结果认得出不是这一次的
    private var loads = 0

    /// 连接走到哪一步、接着做什么（ConnectionPlan.swift）。这里只照它说的做。
    private var plan = ConnectionPlan()
    /// 网页进程被系统收走时开着的那一页
    private var resumeURL: URL?
    private var timers: [ConnectionPlan.Timer: DispatchWorkItem] = [:]
    /// 网页握手成功、接口版本对得上：此后才发送采样。
    private var bridgeActive = false
    private var warnedIncompatible = false

    /// 正在下载的导出文件，下载完了交给分享面板。
    private var downloads: [WKDownload: URL] = [:]

    private var evalStats = EvalStats()

    // MARK: - 视图

    override func loadView() {
        let configuration = configurationWithPages()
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
        host.webView = webView
        host.onSocket = { [weak self] open in self?.socketChanged(open) }
        host.onRemoved = { [weak self] in self?.unpaired() }
        host.onMoved = { [weak self] in
            guard let self = self, let mac = self.host.link?.paired.address else { return }
            self.plan.relocated(to: mac)
        }
    }

    private func configurationWithPages() -> WKWebViewConfiguration {
        let configuration = WKWebViewConfiguration()
        configuration.setURLSchemeHandler(host, forURLScheme: PageAddress.scheme)
        return configuration
    }

    override var prefersStatusBarHidden: Bool { true }
    override var prefersHomeIndicatorAutoHidden: Bool { true }
    // 屏幕边缘的系统手势（下拉通知中心、上滑回主屏）要先拉一下才生效，写到边上不会被抢走
    override var preferredScreenEdgesDeferringSystemGestures: UIRectEdge { .all }

    // MARK: - 连接（docs/ipad-shell.md 4.1 节）

    /// 启动之后还什么都没做（例如由一条认不出的链接启动）：照常启动。
    func startIfIdle() {
        if plan.phase == .idle {
            start()
        }
    }

    /// 启动：有保存的地址就直接加载，否则用 Bonjour 查找。
    func start() {
        loadViewIfNeeded()
        ShellSettings.publishVersion()
        if OwnLibrary.wanted {
            connect(to: MacAddress.own())
            return
        }
        if ShellSettings.takeRediscover() {
            ShellSettings.forget()
        } else if let paired = Paired.saved(), ShellSettings.accepts(paired.address) {
            perform(plan.open(paired.address))
            return
        }
        // 保存的服务不是「设置」里要的那个来源时，重新查找
        if let saved = ShellSettings.savedMac(), ShellSettings.accepts(saved) {
            connect(to: saved)
        } else {
            perform(plan.search())
        }
    }

    /// 忘掉当前的服务并重新查找，例如「设置」里的来源改了，或者由 ``whiteboard-shell://open`` 打开。
    func rediscover() {
        loadViewIfNeeded()
        ShellSettings.forget()
        perform(plan.search())
    }

    /// 回到前台：检查「设置」里的「重新查找 Mac」，以及外壳有没有更新。上次没找到 Mac 的话马上再试。
    func didEnterForeground() {
        guard isViewLoaded, !OwnLibrary.wanted else { return }
        host.link?.wake()
        if ShellSettings.takeRediscover() {
            ShellSettings.forget()
            perform(plan.search())
            return
        }
        if let mac = plan.target ?? plan.opened, !ShellSettings.accepts(mac) {
            rediscover()
            return
        }
        if plan.phase == .open, let mac = plan.opened {
            checkUpdate(mac)
        }
        perform(plan.retry())
    }

    /// 切到后台：没送到的笔迹写完再让系统挂起。
    func didEnterBackground() {
        host.finishWriting()
    }

    func connect(to mac: MacAddress) {
        loadViewIfNeeded()
        perform(plan.open(known(mac)))
    }

    /// 找到的是配对的那台，就用配对存下的地址连：同步和权限都跟着它。
    private func known(_ mac: MacAddress) -> MacAddress {
        guard let paired = Paired.saved(), paired.isActive, paired.matches(mac) else { return mac }
        return paired.address
    }

    /// 照着做 ``plan`` 给出的每一步。
    private func perform(_ actions: [ConnectionPlan.Action]) {
        for action in actions {
            switch action {
            case let .load(mac):
                // 网页进程被系统收走之后回到原来那一页（可能是另一个应用的页面），不是回到首页
                let resume = resumeURL.flatMap { $0.host == mac.host && $0.port == mac.port ? $0 : nil }
                loads += 1
                if resume == nil && PageAddress.carries(mac) {
                    openOwnPage(mac)
                    continue
                }
                let request = URLRequest(
                    url: resume ?? mac.pageURL,
                    cachePolicy: .reloadIgnoringLocalCacheData,
                    timeoutInterval: ConnectionPlan.pageLimitMax
                )
                webView.load(request)
            case .stopLoading:
                NSLog("白板外壳：等不到 %@ 的页面，停止载入", plan.target?.label ?? "-")
                loads += 1
                knock.cancel()
                webView.stopLoading()
            case .browse:
                discovery.onChange = { [weak self] macs in
                    guard let self = self else { return }
                    self.perform(self.plan.discovered(macs, matches: macs.filter(ShellSettings.accepts)))
                }
                discovery.start()
            case .stopBrowsing:
                discovery.stop()
                discovery.onChange = nil
                reach.cancel()
            case let .probe(macs):
                reach.ask(macs) { [weak self] mac in
                    guard let self = self else { return }
                    self.perform(mac.map { self.plan.answered(self.known($0)) } ?? self.plan.silent())
                }
            case let .timer(timer, delay):
                setTimer(timer, after: delay)
            case let .show(screen, cancel):
                show(screen, cancel: cancel)
            }
        }
    }

    // MARK: - 自己带的页面（docs/ipad-shell.md 第 13 节）

    /// 打开自己带的页面，不等 Mac。没连过、也没有搬来过东西的，打开也是一片空白：先看它在不在，不在就照旧说找不到。
    private func openOwnPage(_ mac: MacAddress) {
        let load = loads
        if mac.isOwn || mac.origin != nil {
            do {
                let alone = Paired(origin: PageAddress.library(mac), host: "", port: 0, name: "", library: "", key: "")
                try host.serve(mac.isOwn ? alone : Paired.saved() ?? alone)
                webView.load(URLRequest(url: PageAddress.home(mac)))
            } catch {
                NSLog("白板外壳：打不开 iPad 自己的白板库 %@", error.localizedDescription)
                perform(plan.pageFailed(pageKept: true))
            }
            return
        }
        if moving != nil { return } // 正在搬，搬完会打开最后要的那台
        if OldPages.needed && !triedMoving {
            triedMoving = true
            let moving = OldPages(host: host, in: view, configuration: configurationWithPages)
            self.moving = moving
            moving.move { [weak self] in
                guard let self = self else { return }
                self.moving = nil
                if let target = self.plan.target { self.perform(self.plan.open(target)) }
            }
            return
        }
        let library = PageAddress.library(mac)
        let open = { [weak self] in
            guard let self = self, self.loads == load else { return }
            self.host.serve(mac)
            self.webView.load(URLRequest(url: PageAddress.home(mac)))
        }
        if ShellSettings.opened(library) {
            open()
            return
        }
        knock.ask([mac]) { [weak self] answered in
            guard let self = self, self.loads == load else { return }
            if answered != nil {
                open()
            } else {
                self.perform(self.plan.pageFailed(pageKept: true))
            }
        }
    }

    /// 代连的 WebSocket 连上了，或者没连上、断了。断着的时候留意这台 Mac 是不是换了端口。
    private func socketChanged(_ open: Bool) {
        guard let mac = host.mac, host.link == nil else { return } // 配对了的由 PairLink 自己找
        if open {
            ShellSettings.setOpened(PageAddress.library(mac))
            relocation.stop()
            relocation.onChange = nil
            return
        }
        guard relocation.onChange == nil else { return }
        relocation.onChange = { [weak self] macs in
            guard let self = self else { return }
            for found in macs where self.plan.moved(to: found) {
                NSLog("白板外壳：Mac 换了端口，改用 %@", found.label)
                ShellSettings.save(found)
                self.host.moved(to: found)
                return
            }
        }
        relocation.start()
    }

    private func setTimer(_ timer: ConnectionPlan.Timer, after delay: TimeInterval?) {
        timers.removeValue(forKey: timer)?.cancel()
        // 正在搬家：搬完才打开页面，时限由 OldPages 自己管
        guard let delay = delay, !(timer == .step && moving != nil) else { return }
        let work = DispatchWorkItem { [weak self] in
            guard let self = self else { return }
            self.timers[timer] = nil
            self.perform(self.plan.fired(timer))
        }
        timers[timer] = work
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: work)
    }

    private func show(_ screen: ConnectionPlan.Screen, cancel: Bool) {
        let back: (() -> Void)? = cancel ? { [weak self] in
            guard let self = self else { return }
            self.perform(self.plan.cancel())
        } : nil
        switch screen {
        case .page:
            status.isHidden = true
        case let .connecting(mac):
            status.showConnecting(mac)
        case .searching:
            status.showSearching(cancel: back)
        case .notFound:
            // 从没连上过这台时多说一句怎么用安装页连：路由器可能屏蔽了 Bonjour
            let known = plan.target != nil
            status.showNotFound(known: known, retry: { [weak self] in
                guard let self = self else { return }
                self.perform(self.plan.retry())
            }, cancel: back)
        case let .list(macs):
            status.showList(macs, onPick: { [weak self] mac in
                self?.connect(to: mac)
            }, cancel: back)
        }
    }

    // MARK: - 页面加载

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        // 新页面要重新握手，握手之前不发采样。导航刚开始时还不停：没连上的话原来的页面还在，
        // 停了就没有东西再把它打开，Pencil 从此写不上
        bridgeActive = false
        host.pageGone()
        perform(plan.pageCommitted())
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        pageReady()
    }

    /// 页面能用了：载入完成，或者网页先来握手了（还有小图没到也不用等）。
    private func pageReady() {
        guard plan.phase == .loading else { return }
        perform(plan.pageReady())
        resumeURL = nil
        guard let mac = plan.opened else { return }
        if !mac.isOwn { ShellSettings.save(mac) }
        checkUpdate(mac)
        if askHome && !mac.isOwn && webView.url?.scheme == PageAddress.scheme {
            home.ask(mac) { [weak self] path in
                guard let self = self, self.plan.opened == mac else { return }
                self.webView.load(URLRequest(url: mac.url(path)))
            }
        }
        askHome = false
        #if DEBUG
        ShellCheck.run(in: webView)
        #endif
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed(error, pageKept: true)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failed(error, pageKept: false)
    }

    private func failed(_ error: Error, pageKept: Bool) {
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
            return
        }
        // 点了下载之后导航会以「被策略中断」收场（WebKitErrorDomain 102），页面没动
        if nsError.domain == "WebKitErrorDomain" && nsError.code == 102 {
            return
        }
        // 界面上只说找不到 Mac（docs/ui-text.md），原因进日志
        NSLog("白板外壳：载入 %@ 失败 %@", plan.target?.label ?? "-", String(describing: nsError))
        perform(plan.pageFailed(pageKept: pageKept))
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        NSLog("白板外壳：网页的进程被系统收走，重新载入")
        bridgeActive = false
        host.pageGone()
        resumeURL = webView.url
        perform(plan.pageTerminated())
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
        // 自己带的页面里去 Mac 的地址，和从应用的页面回白板，都要换一条路
        if navigationAction.targetFrame?.isMainFrame != false, let mac = plan.opened ?? plan.target,
           url.scheme == PageAddress.scheme || PageAddress.carries(mac)
        {
            let source: WKFrameInfo? = navigationAction.sourceFrame // 没有网页发起的（App 自己载入的）可能是空的
            let download = navigationAction.shouldPerformDownload
            switch PageAddress.move(to: url, download: download, from: source?.request.url, mac: mac) {
            case .allow:
                if url.scheme == PageAddress.scheme {
                    decisionHandler(.allow)
                    return
                }
            case .refuse:
                NSLog("白板外壳：别的网页要从 Mac 拿 %@，不给", url.path)
                decisionHandler(.cancel)
                return
            case .home:
                decisionHandler(.cancel)
                if mac.origin == nil { host.serve(mac) }
                webView.load(URLRequest(url: PageAddress.home(mac)))
                return
            case let .mac(path):
                decisionHandler(.cancel)
                webView.load(URLRequest(url: mac.url(path)))
                return
            case let .download(path):
                decisionHandler(.cancel)
                host.download(path) { [weak self] file in
                    guard let self = self else { return }
                    if let file = file {
                        self.share(file)
                    } else {
                        self.present(self.alert(title: "导出失败", message: nil), animated: true)
                    }
                }
                return
            }
        }
        // 导出：网页点的是一个带 download 的链接。WKWebView 默认会当成导航，整页跳走，
        // 页面上的白板和 WebSocket 都没了（界面上看到的就是一句连接断开）。
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }
        if [PageAddress.scheme, "http", "https", "about", "blob", "data"].contains(scheme) {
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
        let origin = message.frameInfo.securityOrigin
        if origin.`protocol` == PageAddress.scheme, host.handle(body, library: origin.host) {
            return
        }
        #if DEBUG
        if body["type"] as? String == "say" {
            ShellCheck.say(body["text"] as? String ?? "")
            return
        }
        #endif
        // 页面上的「换一台 Mac」：重新查找，这次即便只有一台也列出来让用户确认
        if body["type"] as? String == "rediscover" {
            perform(plan.search(switching: true))
            return
        }
        if let type = body["type"] as? String, type.hasPrefix("pair") {
            asked(type, body)
            return
        }
        // 页面说正在 / 不再编辑文字框：只在编辑时让随手写接手（用户 2026-12-17：平时写字左下角冒出「字」）
        if let type = body["type"] as? String, type == "scribbleOn" || type == "scribbleOff" {
            setScribble(enabled: type == "scribbleOn")
            return
        }
        guard body["type"] as? String == "hello" else { return }
        pageReady()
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
        if let mac = plan.opened {
            checkUpdate(mac)
        }
    }

    // MARK: - 更新（docs/ipad-shell.md 8.3 节）

    private func checkUpdate(_ mac: MacAddress) {
        guard !mac.isOwn else { return }
        updates.check(mac) { [weak self] version, build in
            self?.install(version, build: build, from: mac)
        }
    }

    /// Mac 带着新外壳：不问，直接交给 TrollStore 装。只在页面载入完、回到前台时走到这里，
    /// 不会在写字中途切走。同一份构建第二次走到这里，说明上次没装上：改成提示并说明。
    ///
    /// 还有笔迹没送到这台 Mac 时先不装：App 里存的是唯一一份。下次回到前台再看。
    private func install(_ version: String, build: String?, from mac: MacAddress) {
        let target = build ?? version
        do {
            let left = try host.kept(library: PageAddress.library(mac)).count
            guard left == 0 else {
                NSLog("白板外壳：还有 %d 项没送到 Mac，先不更新到 %@", left, target)
                return
            }
        } catch {
            NSLog("白板外壳：读不出没送到的笔迹，先不更新到 %@：%@", target, String(describing: error))
            return
        }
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
                message: "在 TrollStore 的设置中打开 URL Scheme\n外壳回到前台时将再次更新"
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
        let message = retry ? "上次自动更新未完成安装\nTrollStore 显示错误时请发回截图" : nil
        let dialog = UIAlertController(title: title, message: message, preferredStyle: .alert)
        dialog.addAction(UIAlertAction(title: "稍后", style: .cancel) { [weak self] _ in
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

    // MARK: - 配对

    /// 页面上点了和配对有关的：配对、移除、马上同步、自动下载 PDF 的开关。
    private func asked(_ type: String, _ body: [String: Any]) {
        switch type {
        case "pair":
            startPairing()
        case "pairRemove":
            guard let link = host.link else { return }
            link.leave { [weak self] in self?.unpaired() }
        case "pairSync":
            host.link?.wake()
        case "pairDownloads":
            PairLink.downloads = body["on"] as? Bool ?? true
            host.link?.load()
            host.showState()
        #if DEBUG
        case "pairWith": // 模拟器没有相机（tools/ipad_offline/steps.js）
            guard let code = (body["text"] as? String).flatMap(URL.init(string:)).flatMap(PairCode.init) else { return }
            pair(code)
        #endif
        default:
            NSLog("白板外壳：不认识页面要的 %@", type)
        }
    }

    private func startPairing() {
        guard presentedViewController == nil else { return }
        let mac = plan.opened.flatMap { $0.isOwn ? nil : $0 }
        present(PairViewController(mac: mac, origin: origin(for:), done: paired(_:)), animated: true)
    }

    /// 配对之后页面用哪个来源：已经有自己的白板库的接着用，不然就是这台 Mac 现在的。
    private func origin(for mac: MacAddress) -> String {
        Paired.saved()?.origin ?? (plan.opened?.isOwn == true ? PageAddress.library(MacAddress.own()) : PageAddress.library(mac))
    }

    /// 由链接来的：二维码用系统相机打开，再点「在白板 App 中打开」。
    func pair(_ code: PairCode) {
        loadViewIfNeeded()
        PairRequest.claim(code.mac, code: code.secret, as: UIDevice.current.name, origin: origin(for: code.mac)) { [weak self] answer in
            guard let self = self else { return }
            switch answer {
            case let .success(paired):
                self.paired(paired)
            case let .failure(why):
                NSLog("白板外壳：用链接配对没有成 %@", String(describing: why))
                self.connect(to: code.mac)
                let expired = why == .wrongCode || why == .expiredCode
                let title = expired ? "二维码已过期" : "无法与 \(code.mac.name ?? code.mac.host) 配对"
                self.present(self.alert(title: title, message: nil), animated: true)
            }
        }
    }

    private func paired(_ paired: Paired) {
        paired.save()
        let address = paired.address
        guard plan.phase == .open, let opened = plan.opened, PageAddress.library(opened) == paired.origin,
              webView.url?.scheme == PageAddress.scheme
        else { return perform(plan.open(address)) }
        settle(paired)
        webView.evaluateJavaScript("window.whiteboardApp && window.whiteboardApp.pairedNow && window.whiteboardApp.pairedNow()")
    }

    /// 移除了：白板都在这台 iPad 上，接着用自己的白板库。
    private func unpaired() {
        guard var paired = Paired.saved(), paired.isActive else { return }
        paired.key = ""
        paired.synced = 0
        paired.save()
        settle(paired)
    }

    /// 配对变了，页面不动，连接重新来。
    private func settle(_ paired: Paired) {
        do {
            try host.serve(paired)
        } catch {
            NSLog("白板外壳：打不开 iPad 自己的白板库 %@", error.localizedDescription)
            present(alert(title: "无法打开 iPad 上的白板库", message: error.localizedDescription), animated: true)
            return
        }
        relocation.stop()
        relocation.onChange = nil
        plan.relocated(to: paired.address)
        host.showState()
        host.reconnect()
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
