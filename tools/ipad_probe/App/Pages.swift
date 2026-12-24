// 同一份页面的两种来源：自定义协议，和 App 里起的 127.0.0.1 小服务。
import Network
import UIKit
import WebKit

let ownScheme = "wbprobe"
let ownOrigin = "wbprobe://app"
let loopbackPort: UInt16 = 18977
let loopbackOrigin = "http://127.0.0.1:18977"

struct Failure: LocalizedError {
    let errorDescription: String?
    init(_ text: String) { errorDescription = text }
}

enum Assets {
    /// 包里 web 文件夹下的一个文件；没有时说清楚是哪个。
    static func read(_ path: String) throws -> (Data, String) {
        let root = Bundle.main.bundleURL.appendingPathComponent("web").standardizedFileURL
        let file = root.appendingPathComponent(path).standardizedFileURL
        guard file.path.hasPrefix(root.path + "/") else { throw Failure("不在 web 里：\(path)") }
        let types = ["html": "text/html", "js": "text/javascript"]
        return (try Data(contentsOf: file), (types[file.pathExtension] ?? "text/plain") + "; charset=utf-8")
    }
}

/// 自定义协议。/echo 回答收到了几个字节：看页面 POST 的内容到不到得了这里。
final class OwnScheme: NSObject, WKURLSchemeHandler {
    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url else { return }
        var status = 200, body = Data(), type = "text/plain; charset=utf-8"
        if url.path == "/echo" {
            body = Data(received(task.request).utf8)
        } else {
            do { (body, type) = try Assets.read(url.path) } catch {
                (status, body) = (404, Data(error.localizedDescription.utf8))
            }
        }
        let headers = [
            "Content-Type": type, "Content-Length": "\(body.count)",
            "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*",
        ]
        task.didReceive(HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!)
        task.didReceive(body)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}

    private func received(_ request: URLRequest) -> String {
        if let data = request.httpBody { return "\(data.count) 字节" }
        guard let stream = request.httpBodyStream else { return "没有内容" }
        stream.open()
        defer { stream.close() }
        var total = 0, buffer = [UInt8](repeating: 0, count: 65536)
        while true {
            let n = stream.read(&buffer, maxLength: buffer.count)
            if n <= 0 { return n < 0 ? "读到一半出错" : "\(total) 字节（流）" }
            total += n
        }
    }
}

/// 只听 127.0.0.1 的小服务，加一个原样送回的 WebSocket（端口加一）。
@MainActor
final class Loopback {
    private var listeners: [NWListener] = []

    func start() async throws {
        guard listeners.isEmpty else { return }
        try await listen(loopbackPort, socket: false)
        try await listen(loopbackPort + 1, socket: true)
    }

    /// 等到端口真的放开才返回。
    func stop() async {
        for listener in listeners {
            await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
                listener.stateUpdateHandler = { if case .cancelled = $0 { done.resume() } }
                listener.cancel()
            }
        }
        listeners = []
    }

    private func listen(_ port: UInt16, socket: Bool) async throws {
        let setup = NWParameters.tcp
        setup.allowLocalEndpointReuse = true
        setup.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: port)!)
        if socket {
            let options = NWProtocolWebSocket.Options()
            options.autoReplyPing = true
            setup.defaultProtocolStack.applicationProtocols.insert(options, at: 0)
        }
        let listener = try NWListener(using: setup)
        listener.newConnectionHandler = { connection in
            connection.start(queue: .main)
            if socket { Loopback.echo(connection) } else { Loopback.answer(connection, Data()) }
        }
        try await withCheckedThrowingContinuation { (ready: CheckedContinuation<Void, Error>) in
            listener.stateUpdateHandler = { state in
                switch state {
                case .ready: listener.stateUpdateHandler = nil; ready.resume()
                case let .failed(error): listener.stateUpdateHandler = nil; ready.resume(throwing: error)
                default: break
                }
            }
            listener.start(queue: .main)
        }
        listeners.append(listener)
    }

    private nonisolated static func answer(_ connection: NWConnection, _ before: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { data, _, done, error in
            let request = before + (data ?? Data())
            guard request.range(of: Data("\r\n\r\n".utf8)) != nil else {
                if done || error != nil { connection.cancel() } else { answer(connection, request) }
                return
            }
            let target = String(decoding: request, as: UTF8.self).split(separator: " ").dropFirst().first ?? "/"
            var status = "200 OK", body = Data(), type = "text/plain; charset=utf-8"
            do { (body, type) = try Assets.read(String(target.prefix { $0 != "?" })) } catch {
                (status, body) = ("404 Not Found", Data(error.localizedDescription.utf8))
            }
            let head = "HTTP/1.1 \(status)\r\nContent-Type: \(type)\r\nContent-Length: \(body.count)\r\n"
                + "Cache-Control: no-store\r\nConnection: close\r\n\r\n"
            connection.send(content: Data(head.utf8) + body, completion: .contentProcessed { _ in connection.cancel() })
        }
    }

    private nonisolated static func echo(_ connection: NWConnection) {
        connection.receiveMessage { data, context, _, error in
            guard let data = data, let context = context, error == nil else { return connection.cancel() }
            connection.send(content: data, contentContext: context, completion: .contentProcessed { _ in echo(connection) })
        }
    }
}

/// 一个能等它载入完、能跑脚本拿回一段文字的 WKWebView。
@MainActor
final class Web: NSObject, WKNavigationDelegate {
    let view: WKWebView
    private var loading: CheckedContinuation<Void, Error>?

    init(in parent: UIView, handler: (WKScriptMessageHandler, String)? = nil) {
        let setup = WKWebViewConfiguration()
        setup.setURLSchemeHandler(OwnScheme(), forURLScheme: ownScheme)
        if let (target, name) = handler { setup.userContentController.add(target, name: name) }
        view = WKWebView(frame: CGRect(x: 0, y: 0, width: 1, height: 1), configuration: setup)
        super.init()
        view.navigationDelegate = self
        parent.addSubview(view)
    }

    func load(_ start: (WKWebView) -> Void) async throws {
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            loading = done
            start(view)
        }
    }

    func open(_ address: String) async throws {
        try await load { _ = $0.load(URLRequest(url: URL(string: address)!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)) }
    }

    /// 脚本要返回字符串。
    func run(_ script: String, _ arguments: [String: Any] = [:]) async throws -> String {
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<String, Error>) in
            view.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page) { result in
                switch result {
                case let .success(value): done.resume(returning: value as? String ?? "没有返回文字：\(value)")
                case let .failure(error):
                    let info = (error as NSError).userInfo
                    done.resume(throwing: Failure("\(info["WKJavaScriptExceptionMessage"] ?? error.localizedDescription)"))
                }
            }
        }
    }

    func close() { view.removeFromSuperview() }

    private func finish(_ error: Error?) {
        let done = loading
        loading = nil
        if let error = error { done?.resume(throwing: error) } else { done?.resume() }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { finish(nil) }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { finish(error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { finish(error) }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { finish(Failure("网页的进程没了")) }
}
