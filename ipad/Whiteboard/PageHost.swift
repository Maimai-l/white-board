import UIKit
import WebKit

/// App 自己带的页面：替它从包里拿文件，把别的请求和 WebSocket 转给 Mac，没送到的笔迹记进文件
/// （docs/ipad-shell.md 第 13 节）。
///
/// 除了写文件和读请求的内容，都在主线程上：``WKURLSchemeTask`` 停掉之后再碰它会崩，在一个线程上才说得准先后。
final class PageHost: NSObject, WKURLSchemeHandler, URLSessionDataDelegate, URLSessionWebSocketDelegate {
    /// 现在连的 Mac。Mac 应用换了端口就跟着改（``moved``）。
    private(set) var mac: MacAddress?
    weak var webView: WKWebView?
    /// 代连的 WebSocket 连上了 / 没连上或者断了
    var onSocket: ((Bool) -> Void)?

    /// 整块白板是一条消息：系统默认的 1 MB 不够，一块写满的板有十几 MB
    private static let longestMessage = 512 << 20
    private static let patience: TimeInterval = 600

    private struct Exchange {
        let task: WKURLSchemeTask
        let work: URLSessionDataTask
        let path: String
        var response: HTTPURLResponse?
        /// 要存下来的（页图、封面）先攒着
        var body: Data?
    }

    private var exchanges: [Int: Exchange] = [:]
    /// 网页还等着回答的；停掉的不在里面
    private var waiting: Set<ObjectIdentifier> = []
    private var sockets: [String: URLSessionWebSocketTask] = [:]
    private var ownSockets: Set<String> = []
    /// 网页要了连接、还没定连哪一边的
    private var opening: Set<String> = []
    /// 握手时要说「跟着我看的这块」的
    private var leading: Set<String> = []
    /// Mac 有回音。没有的时候页图和封面用存着的
    private var reachable = true
    private var own: OwnLibrary?
    /// 配对的 Mac。页面连它还是连 iPad 自己的白板库，由它定
    private(set) var link: PairLink?
    /// Mac 上移除了这台 iPad
    var onRemoved: (() -> Void)?
    /// 配对的 Mac 换了地址
    var onMoved: (() -> Void)?

    private let files = DispatchQueue(label: "whiteboard.kept", qos: .userInitiated)
    private let keptFolder: URL
    private let originals: Originals
    private let pages = URLCache(memoryCapacity: 32 << 20, diskCapacity: 512 << 20, directory: PageHost.cacheFolder)

    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.default
        config.urlCache = nil // 自己存（pages）：端口变了也认得
        config.httpCookieStorage = nil
        config.timeoutIntervalForRequest = PageHost.patience
        config.httpMaximumConnectionsPerHost = 8
        config.waitsForConnectivity = false
        return URLSession(configuration: config, delegate: self, delegateQueue: .main)
    }()

    private static var cacheFolder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("mac-pages")
    }

    private static var support: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    }

    override init() {
        let support = PageHost.support
        keptFolder = support.appendingPathComponent("Unsent")
        originals = Originals(folder: support.appendingPathComponent("Originals"))
        super.init()
    }

    // MARK: - 哪台 Mac

    private func library() throws -> OwnLibrary {
        if let own = own { return own }
        let own = try OwnLibrary(folder: PageHost.support.appendingPathComponent("Boards"))
        own.onMessage = { [weak self] socket, text in
            self?.tell(socket, text == nil ? "close" : "message", text)
        }
        self.own = own
        return own
    }

    /// iPad 有自己的白板库：没有配对时只用它，配对了的和 Mac 同步。打不开就说原因。
    func serve(_ paired: Paired) throws {
        let own = try library()
        if link?.paired.key != paired.key {
            link?.stop()
            link = nil
            if paired.isActive {
                let link = try PairLink(paired, own: own, folder: PageHost.support.appendingPathComponent("Sync"))
                link.onLeave = { [weak self] in self?.leaveOwn() }
                link.onState = { [weak self] in self?.showState() }
                link.onRemoved = { [weak self] in self?.onRemoved?() }
                link.onMoved = { [weak self] in
                    guard let self = self, let link = self.link else { return }
                    self.moved(to: link.paired.address)
                    self.onMoved?()
                }
                self.link = link
            }
        }
        place(paired.address)
    }

    /// 要载入这台 Mac 的页面了，没有配对的。
    func serve(_ mac: MacAddress) {
        link?.stop()
        link = nil
        place(mac)
    }

    /// 现在由 iPad 自己的白板库回答：没有配对的 Mac，或者它不在。
    private var servesOwn: Bool {
        guard own != nil, let mac = mac else { return false }
        return mac.isOwn || (link != nil && (link?.side == .own || !reachable))
    }

    private func place(_ mac: MacAddress) {
        self.mac = mac
        reachable = true
        guard let controller = webView?.configuration.userContentController else { return }
        controller.removeAllUserScripts()
        controller.addUserScript(WKUserScript(
            source: "if (location.protocol === \"\(PageAddress.scheme):\") window.whiteboardApp = \(PageHost.json(about(mac)));",
            injectionTime: .atDocumentStart,
            forMainFrameOnly: true
        ))
    }

    /// 告诉页面的：地址，和配对的样子（没有配对时 ``paired`` 是 null）。
    private func about(_ mac: MacAddress) -> [String: Any] {
        var about: [String: Any] = ["mac": PageHost.about(mac), "own": mac.isOwn]
        // 没有配对也要写出来：旧外壳没有这一项，页面靠它分得清
        about["paired"] = link?.state ?? NSNull()
        return about
    }

    /// 开着的页面不动，之后的请求走新的地址。
    func moved(to mac: MacAddress) {
        place(mac)
        showState()
    }

    /// 配对的样子变了。
    func showState() {
        guard let mac = mac else { return }
        let about = PageHost.json(self.about(mac))
        run("""
        window.whiteboardApp && (Object.assign(window.whiteboardApp, \(about)), \
        window.whiteboardApp.changed && window.whiteboardApp.changed())
        """)
    }

    /// 页面没了（换了一页、网页进程被收走）：它的连接都断开。
    func pageGone() {
        for socket in sockets.values { socket.cancel() }
        sockets = [:]
        ownSockets.forEach { own?.close($0) }
        ownSockets = []
        opening = []
        leading = []
    }

    /// 页面的连接都断开，它过一会儿会再来要：配对有了变化，要重新定连哪一边。
    func reconnect() {
        let open = Set(sockets.keys).union(ownSockets).union(opening)
        pageGone()
        open.forEach { tell($0, "close") }
    }

    /// 和 Mac 一样了：离开自己的白板库，页面再来要连接时连 Mac。
    private func leaveOwn() {
        let open = ownSockets
        ownSockets = []
        for id in open {
            own?.close(id)
            tell(id, "close")
        }
    }

    private static func about(_ mac: MacAddress) -> [String: Any] {
        ["host": mac.host, "port": mac.port, "name": mac.name ?? ""]
    }

    private static func json(_ value: Any) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: .fragmentsAllowed) else { return "null" }
        return String(decoding: data, as: UTF8.self)
    }

    private func run(_ script: String) {
        webView?.evaluateJavaScript(script) { _, error in
            if let error = error {
                NSLog("白板外壳：PageHost.run 网页没有执行 %@", String(describing: error))
            }
        }
    }

    // MARK: - 页面要的东西

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url else { return }
        waiting.insert(ObjectIdentifier(task))
        switch PageAddress.target(of: url) {
        case let .file(name): sendFile(name, to: task)
        case .blank: answer(task, status: 200, type: PageAddress.type(of: "blank.html"), body: Data("<!DOCTYPE html>".utf8))
        case .unsent:
            guard trusts(task, url.host ?? "") else { return }
            sendUnsent(to: task, library: PageAddress.library(url.host ?? ""))
        case .space:
            guard trusts(task, mac.map { PageAddress.library($0) } ?? "") else { return }
            let tell = { [weak self] (bytes: Int) -> Void in
                self?.answer(task, status: 200, type: "application/json", body: Data("{\"documents\": \(bytes)}".utf8))
            }
            if let own = own { own.documentSize(tell) } else { tell(0) }
        case let .mac(path):
            // 换 Mac 的一瞬间，旧页面还在：它的请求不能送到新的那台
            guard trusts(task, mac.map { PageAddress.library($0) } ?? "") else { return }
            forward(path, for: task)
        }
    }

    /// 不是自带的页面发来的，回掉。
    private func trusts(_ task: WKURLSchemeTask, _ library: String) -> Bool {
        let request = task.request
        let origin = request.value(forHTTPHeaderField: "Origin")
        if request.url?.host.map(PageAddress.library) == PageAddress.library(library),
           PageAddress.trusts(document: request.mainDocumentURL, origin: origin, library: PageAddress.library(library))
        {
            return true
        }
        NSLog("白板外壳：不转发 %@，页面 %@，来源 %@", request.url?.path ?? "-", request.mainDocumentURL?.absoluteString ?? "-", origin ?? "-")
        fail(task, URLError(.noPermissionsToReadFile))
        return false
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {
        waiting.remove(ObjectIdentifier(task))
        for (id, exchange) in exchanges where exchange.task === task {
            exchanges[id] = nil
            exchange.work.cancel()
        }
    }

    private func sendFile(_ name: String, to task: WKURLSchemeTask) {
        let url = Bundle.main.bundleURL.appendingPathComponent("pages").appendingPathComponent(name)
        guard let data = try? Data(contentsOf: url) else {
            NSLog("白板外壳：包里没有 %@", name)
            answer(task, status: 404, type: "text/plain", body: Data())
            return
        }
        answer(task, status: 200, type: PageAddress.type(of: name), body: data)
    }

    private func answer(_ task: WKURLSchemeTask, status: Int, type: String, body: Data) {
        guard waiting.remove(ObjectIdentifier(task)) != nil, let url = task.request.url,
              let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: [
                  "Content-Type": type, "Content-Length": "\(body.count)", "Cache-Control": "no-store",
              ])
        else { return }
        task.didReceive(response)
        task.didReceive(body)
        task.didFinish()
    }

    private func fail(_ task: WKURLSchemeTask, _ error: Error) {
        guard waiting.remove(ObjectIdentifier(task)) != nil else { return }
        task.didFailWithError(error)
    }

    // MARK: - 转给 Mac

    private func forward(_ path: String, for task: WKURLSchemeTask) {
        guard let mac = mac else { return fail(task, URLError(.cannotFindHost)) }
        let request = task.request
        // 网页已经在自己导出：这时连上了 Mac，也接着由 iPad 画
        let drawing = own != nil && path.hasPrefix("/api/export/") && path.hasSuffix("/drawn")
        if servesOwn || drawing { return answerOwn(path, for: task) }
        if request.httpMethod == "GET", let saved = saved(path) {
            // 内容不会变的页图不用再问；Mac 不在时，存过的都拿来用
            let forever = saved.response.value(forHTTPHeaderField: "Cache-Control")?.contains("immutable") == true
            if reachable { seen(path) }
            if forever || !reachable { return send(saved.response, saved.data, to: task) }
        }
        if request.httpMethod == "GET", !reachable, drawn(path, for: task) { return }
        var onward = URLRequest(url: mac.url(path), cachePolicy: request.cachePolicy, timeoutInterval: PageHost.patience)
        onward.httpMethod = request.httpMethod
        authorize(&onward)
        for (name, value) in request.allHTTPHeaderFields ?? [:] where PageAddress.passes(header: name) {
            onward.setValue(value, forHTTPHeaderField: name)
        }
        if let body = request.httpBody {
            onward.httpBody = body
            start(onward, path, for: task)
        } else if let stream = request.httpBodyStream {
            DispatchQueue.global(qos: .userInitiated).async {
                let body = Result { try PageHost.read(stream) }
                DispatchQueue.main.async { [weak self] in
                    switch body {
                    case let .success(data):
                        onward.httpBody = data
                        self?.start(onward, path, for: task)
                    case let .failure(error):
                        NSLog("白板外壳：读不出网页要发的内容 %@", String(describing: error))
                        self?.fail(task, error)
                    }
                }
            }
        } else {
            start(onward, path, for: task)
        }
    }

    /// 配对的 iPad 每个请求都说自己是谁，不受 Mac 上「浏览器访问权限」的限制。
    private func authorize(_ request: inout URLRequest) {
        guard let link = link else { return }
        request.setValue(link.paired.authorization, forHTTPHeaderField: "Authorization")
    }

    /// iPad 自己的白板库回答。能做什么写在首页里，和 Mac 发的一样。
    private func answerOwn(_ path: String, for task: WKURLSchemeTask) {
        if path.hasPrefix("/?") {
            let page = Data("<!DOCTYPE html><html data-perms=\"clear export manage settings\"></html>".utf8)
            return answer(task, status: 200, type: PageAddress.type(of: "index.html"), body: page)
        }
        let method = task.request.httpMethod ?? "GET"
        let ask = { [weak self] (body: Data) -> Void in
            self?.own?.ask(method, path, body) { reply in
                guard let self = self else { return }
                if method == "POST", reply.status == 200 { self.link?.posted(path) }
                // 还没有下载的 PDF：连着 Mac 时看过的页图还存着
                if method == "GET", reply.status != 200, let saved = self.saved(path) {
                    return self.send(saved.response, saved.data, to: task)
                }
                self.answer(task, status: reply.status, type: reply.type, body: reply.body)
            }
        }
        if let body = task.request.httpBody { return ask(body) }
        guard let stream = task.request.httpBodyStream else { return ask(Data()) }
        DispatchQueue.global(qos: .userInitiated).async {
            let body = Result { try PageHost.read(stream) }
            DispatchQueue.main.async { [weak self] in
                switch body {
                case let .success(data): ask(data)
                case let .failure(error):
                    NSLog("白板外壳：读不出网页要发的内容 %@", String(describing: error))
                    self?.fail(task, error)
                }
            }
        }
    }

    private static func read(_ stream: InputStream) throws -> Data {
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 256 << 10)
        while true {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count < 0 { throw stream.streamError ?? URLError(.cannotDecodeRawData) }
            if count == 0 { return data }
            data.append(buffer, count: count)
        }
    }

    private func start(_ request: URLRequest, _ path: String, for task: WKURLSchemeTask) {
        guard waiting.contains(ObjectIdentifier(task)) else { return }
        let work = session.dataTask(with: request)
        let keep = request.httpMethod == "GET" && PageAddress.keeps(path)
        exchanges[work.taskIdentifier] = Exchange(task: task, work: work, path: path, response: nil, body: keep ? Data() : nil)
        work.resume()
    }

    private func send(_ response: HTTPURLResponse, _ data: Data, to task: WKURLSchemeTask) {
        guard waiting.remove(ObjectIdentifier(task)) != nil else { return }
        task.didReceive(PageHost.dressed(response, for: task))
        task.didReceive(data)
        task.didFinish()
    }

    /// Mac 的回答换成网页要的那个地址的。
    private static func dressed(_ response: HTTPURLResponse, for task: WKURLSchemeTask) -> URLResponse {
        var headers: [String: String] = [:]
        for (name, value) in response.allHeaderFields {
            if let name = name as? String, let value = value as? String, PageAddress.returns(header: name) {
                headers[name] = value
            }
        }
        guard let url = task.request.url,
              let dressed = HTTPURLResponse(
                  url: url, statusCode: response.statusCode, httpVersion: "HTTP/1.1", headerFields: headers
              )
        else { return response }
        return dressed
    }

    func urlSession(
        _ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
        completionHandler: @escaping (URLSession.ResponseDisposition) -> Void
    ) {
        guard let exchange = exchanges[dataTask.taskIdentifier], let http = response as? HTTPURLResponse else {
            return completionHandler(.cancel)
        }
        exchanges[dataTask.taskIdentifier]?.response = http
        exchange.task.didReceive(PageHost.dressed(http, for: exchange.task))
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard let exchange = exchanges[dataTask.taskIdentifier] else { return }
        exchanges[dataTask.taskIdentifier]?.body?.append(data)
        exchange.task.didReceive(data)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let socket = task as? URLSessionWebSocketTask {
            return ended(socket, error)
        }
        guard let exchange = exchanges.removeValue(forKey: task.taskIdentifier) else { return }
        guard let error = error else {
            waiting.remove(ObjectIdentifier(exchange.task))
            exchange.task.didFinish()
            if let response = exchange.response, let body = exchange.body { save(response, body, exchange.path) }
            if exchange.response?.statusCode == 200 { seen(exchange.path) }
            return
        }
        // 还什么都没给：用存着的，或者自己画
        if exchange.response == nil, exchange.task.request.httpMethod == "GET" {
            return without(exchange.path, exchange.task, error)
        }
        fail(exchange.task, error)
    }

    /// Mac 没有给：存过的用存着的，有原件的页自己画，别的说拿不到。
    private func without(_ path: String, _ task: WKURLSchemeTask, _ error: Error) {
        if link != nil { return answerOwn(path, for: task) }
        if let saved = saved(path) { return send(saved.response, saved.data, to: task) }
        if !drawn(path, for: task) { fail(task, error) }
    }

    // MARK: - 自己画的页

    /// 刚从 Mac 看到这一页：把它的原件也存下来。
    private func seen(_ path: String) {
        guard link == nil, let mac = mac, let sheet = PageAddress.sheet(path) else { return } // 配对了的由同步下载
        originals.want(sheet.board, from: mac)
    }

    /// 是文档板的一页，而且有原件：自己画了给网页，返回 true。
    private func drawn(_ path: String, for task: WKURLSchemeTask) -> Bool {
        guard let mac = mac, let sheet = PageAddress.sheet(path) else { return false }
        return originals.draw(sheet, library: PageAddress.library(mac)) { [weak self] data in
            guard let self = self else { return }
            guard let data = data else { return self.fail(task, URLError(.cannotDecodeContentData)) }
            self.answer(task, status: 200, type: "image/jpeg", body: data)
        }
    }

    // MARK: - 存着的页图和封面

    /// 按白板库和路径存，不带端口。
    private func key(_ path: String) -> URLRequest? {
        guard let mac = mac, PageAddress.keeps(path) else { return nil }
        return URL(string: "http://\(PageAddress.library(mac))\(path)").map { URLRequest(url: $0) }
    }

    private func saved(_ path: String) -> (response: HTTPURLResponse, data: Data)? {
        guard let key = key(path), let found = pages.cachedResponse(for: key),
              let response = found.response as? HTTPURLResponse
        else { return nil }
        return (response, found.data)
    }

    private func save(_ response: HTTPURLResponse, _ body: Data, _ path: String) {
        guard response.statusCode == 200, !body.isEmpty, let key = key(path) else { return }
        pages.storeCachedResponse(CachedURLResponse(response: response, data: body, storagePolicy: .allowed), for: key)
    }

    // MARK: - 网页发来的消息

    /// 网页的消息是给这里的就办，返回 true。``library`` 是发来的页面属于哪台 Mac。
    func handle(_ body: [String: Any], library: String) -> Bool {
        switch body["type"] as? String {
        case "socket":
            guard let id = body["id"] as? String else { return true }
            switch body["act"] as? String {
            case "open": openSocket(id, library)
            case "send": sendText(body["text"] as? String ?? "", id)
            case "lost": // 网页等不到回音（Mac 睡着时连接既不报错也不关），不等了
                guard let socket = sockets.removeValue(forKey: id) else {
                    closeOwn(id)
                    return true
                }
                socket.cancel()
                unanswered("没有回音")
            default:
                closeOwn(id)
                sockets.removeValue(forKey: id)?.cancel(with: .normalClosure, reason: nil)
            }
            return true
        case "keep":
            keep(
                body["text"] as? String ?? "", library, whole: body["whole"] as? Bool ?? false,
                aside: body["aside"] as? Bool ?? false, drop: body["drop"] as? [String] ?? []
            )
            return true
        default:
            return false
        }
    }

    // MARK: - iPad 自己的白板库的连接

    private func openOwn(_ id: String) {
        ownSockets.insert(id)
        own?.open(id)
        tell(id, "open")
    }

    private func closeOwn(_ id: String) {
        opening.remove(id)
        leading.remove(id)
        if ownSockets.remove(id) != nil { own?.close(id) }
    }

    // MARK: - 代连 WebSocket

    // 网页自己连不了：它会带上 App 的来源，Mac 当成别的网站拒绝。这里连的没有来源，旧版本的 Mac 应用也收。

    private func openSocket(_ id: String, _ library: String) {
        // 换 Mac 的一瞬间，旧页面还会要连接：给了它，写给那一台的就送到这一台了
        guard let mac = mac, PageAddress.library(mac) == library else {
            return NSLog("白板外壳：%@ 的页面要连接，现在连的不是它", library)
        }
        if mac.isOwn { return openOwn(id) }
        guard let link = link else { return openMac(id) }
        opening.insert(id)
        link.opening { [weak self, weak link] side, lead in
            // 等的时候网页自己不等了，或者配对变了
            guard let self = self, self.link === link, self.opening.remove(id) != nil else { return }
            if lead { self.leading.insert(id) }
            if side == .own { self.openOwn(id) } else { self.openMac(id) }
        }
    }

    private func openMac(_ id: String) {
        guard let mac = mac, let url = URL(string: "ws://\(mac.host):\(mac.port)/ws") else { return tell(id, "close") }
        var request = URLRequest(url: url)
        authorize(&request)
        let socket = session.webSocketTask(with: request)
        socket.maximumMessageSize = PageHost.longestMessage
        sockets[id] = socket
        socket.resume()
        listen(socket)
    }

    private func sendText(_ said: String, _ id: String) {
        var text = said
        if text.hasPrefix("{\"t\":\"hello\""), leading.remove(id) != nil {
            text = "{\"lead\":true," + text.dropFirst()
        }
        link?.said(said)
        if ownSockets.contains(id) {
            own?.receive(text, from: id)
            return
        }
        guard let socket = sockets[id] else { return }
        socket.send(.string(text)) { [weak self] error in
            guard let error = error else { return }
            DispatchQueue.main.async { self?.ended(socket, error) }
        }
    }

    private func listen(_ socket: URLSessionWebSocketTask) {
        socket.receive { [weak self] result in
            DispatchQueue.main.async {
                guard let self = self, let id = self.id(of: socket) else { return }
                switch result {
                case let .success(.string(text)):
                    self.link?.heard(text)
                    self.tell(id, "message", text)
                    self.listen(socket)
                case .success:
                    self.listen(socket)
                case let .failure(error):
                    self.ended(socket, error)
                }
            }
        }
    }

    private func id(of socket: URLSessionWebSocketTask) -> String? {
        sockets.first { $0.value === socket }?.key
    }

    private func tell(_ id: String, _ event: String, _ text: String? = nil) {
        let data = text.map { ", \(PageHost.json($0))" } ?? ""
        run("window.whiteboardApp && whiteboardApp.socket && whiteboardApp.socket(\"\(id)\", \"\(event)\"\(data))")
    }

    func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask, didOpenWithProtocol protocol: String?) {
        guard let id = id(of: webSocketTask) else { return }
        reachable = true
        tell(id, "open")
        onSocket?(true)
    }

    private func ended(_ socket: URLSessionWebSocketTask, _ error: Error?) {
        guard let id = id(of: socket) else { return } // 网页自己关的，或者已经说过了
        sockets[id] = nil
        socket.cancel()
        tell(id, "close")
        unanswered(error.map { ($0 as NSError).localizedDescription } ?? "对方关了")
    }

    /// Mac 没了。正等着它给的都不接着等：页图和封面用存着的或者自己画，别的说拿不到，让网页往下走。例如白板库打开前
    /// 要问有哪些应用，等着的话整个白板库都出不来。发东西的（POST）不动：Mac 可能已经收到了。
    private func unanswered(_ why: String) {
        NSLog("白板外壳：和 Mac 的连接断了 %@", why)
        reachable = false
        link?.lost()
        for (id, exchange) in exchanges where exchange.task.request.httpMethod == "GET" && exchange.response == nil {
            exchanges[id] = nil
            exchange.work.cancel()
            without(exchange.path, exchange.task, URLError(.timedOut))
        }
        onSocket?(false)
    }

    // MARK: - 没送到的笔迹

    /// ``drop``：网页说不要了的几项（Mac 收到了，或者并进了别的一步）。
    private func keep(_ text: String, _ library: String, whole: Bool, aside: Bool, drop: [String]) {
        let file = KeptFile(folder: keptFolder, library: library)
        files.async { [weak self] in
            do {
                if whole {
                    try file.replace(text, aside: aside)
                } else {
                    try file.append(text)
                }
                OldPages.dropped(drop)
                guard whole && aside else { return }
                DispatchQueue.main.async { self?.run("window.whiteboardApp && whiteboardApp.keptAside && whiteboardApp.keptAside()") }
            } catch {
                NSLog("白板外壳：没送到的笔迹写不进文件 %@", error.localizedDescription)
                let message = PageHost.json(error.localizedDescription)
                DispatchQueue.main.async {
                    self?.run("window.whiteboardApp && whiteboardApp.keepFailed && whiteboardApp.keepFailed(\(message))")
                }
            }
        }
    }

    /// 搬家时用：接在这台 Mac 的文件末尾，落了盘才返回。
    func keepNow(_ line: String, library: String) throws {
        let file = KeptFile(folder: keptFolder, library: library)
        try files.sync { try file.append(line) }
    }

    /// 搬家时用：这台 Mac 的文件里现在有哪些没送到的。
    func kept(library: String) throws -> Set<String> {
        let file = KeptFile(folder: keptFolder, library: library)
        return try files.sync { KeptFile.cids(in: try file.read()) }
    }

    /// 切到后台：排着队的写完再让系统挂起。
    func finishWriting() {
        var ticket = UIBackgroundTaskIdentifier.invalid
        ticket = UIApplication.shared.beginBackgroundTask(withName: "whiteboard.kept") {
            UIApplication.shared.endBackgroundTask(ticket)
            ticket = .invalid
        }
        let finished = {
            if ticket != .invalid { UIApplication.shared.endBackgroundTask(ticket) }
            ticket = .invalid
        }
        // 网页切到后台时还会再写一批，等一下再看
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [files, own, link] in
            files.async {
                DispatchQueue.main.async {
                    guard let own = own else { return finished() }
                    own.saveNow {
                        if let link = link { link.finish(finished) } else { finished() }
                    }
                }
            }
        }
    }

    private func sendUnsent(to task: WKURLSchemeTask, library: String) {
        let file = KeptFile(folder: keptFolder, library: library)
        files.async { [weak self] in
            let read = Result { try file.read() }
            DispatchQueue.main.async {
                guard let self = self else { return }
                switch read {
                case let .success(data): self.answer(task, status: 200, type: "application/x-ndjson", body: data)
                case let .failure(error):
                    NSLog("白板外壳：读不出没送到的笔迹 %@", error.localizedDescription)
                    self.answer(task, status: 500, type: "text/plain", body: Data())
                }
            }
        }
    }

    // MARK: - 下载

    /// 从 Mac 下载一个文件到临时目录：自定义协议上的链接系统不会当成下载。
    func download(_ path: String, done: @escaping (URL?) -> Void) {
        guard let mac = mac else { return done(nil) }
        var request = URLRequest(url: mac.url(path))
        authorize(&request)
        URLSession.shared.downloadTask(with: request) { file, response, error in
            var saved: URL?
            do {
                if let error = error { throw error }
                guard let file = file, let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                    throw URLError(.badServerResponse)
                }
                let folder = FileManager.default.temporaryDirectory.appendingPathComponent("export-\(UUID().uuidString)")
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                let target = folder.appendingPathComponent(http.suggestedFilename ?? "whiteboard")
                try FileManager.default.moveItem(at: file, to: target)
                saved = target
            } catch {
                NSLog("白板外壳：下载 %@ 失败 %@", path, error.localizedDescription)
            }
            DispatchQueue.main.async { done(saved) }
        }.resume()
    }
}
