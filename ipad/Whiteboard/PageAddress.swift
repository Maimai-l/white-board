import Foundation

/// App 自己带的页面的地址（docs/ipad-shell.md 第 13 节）。只有判断，用例在 ipad/Tests/main.swift。
///
/// 每台 Mac 一个来源 ``wbapp://<主机名>/``：网页存的东西（看过的白板、没送到的笔迹）按来源分开，写给一台 Mac 的
/// 不会送到另一台。端口不算在里面：Mac 应用换了端口还是同一台。
enum PageAddress {
    static let scheme = "wbapp"

    /// 这台 Mac 的白板库的名字，也是地址里的主机名。大小写不同的是同一台。
    static func library(_ host: String) -> String {
        host.lowercased()
    }

    static func library(_ mac: MacAddress) -> String {
        mac.origin ?? library(mac.host)
    }

    static func home(_ mac: MacAddress) -> URL {
        URL(string: "\(scheme)://\(library(mac))/?role=ipad")!
    }

    /// 白板才用自带的页面；别的服务（例如 qb）的页面还是从它自己那里来。
    static func carries(_ mac: MacAddress) -> Bool {
        mac.source == MacAddress.defaultSource && mac.path == MacAddress.defaultPath
    }

    enum Target: Equatable {
        /// 包里的文件，``pages`` 目录下的路径
        case file(String)
        /// 没送到的操作（KeptFile）
        case unsent
        /// 自己存着的 PDF 占多大，设置里写着
        case space
        /// 空白页，搬家用（OldPages）
        case blank
        /// 转给 Mac：路径和参数
        case mac(String)
    }

    /// 页面要的一个地址由谁给。
    static func target(of url: URL) -> Target {
        let path = url.path
        switch path {
        case "", "/":
            return .file("index.html")
        case "/_app/unsent":
            return .unsent
        case "/_app/space":
            return .space
        case "/_app/blank":
            return .blank
        case "/_app/index":
            // Mac 发的首页，网页从里面读这台设备的权限。home：Mac 设了 iPad 首页时也不跳走
            return .mac("/?role=ipad&home=1")
        default:
            break
        }
        // 只认这两个目录，路径里带 .. 的不给
        if path.hasPrefix("/static/") || path.hasPrefix("/inksync/") {
            let safe = !path.split(separator: "/").contains("..")
            return .file(safe ? String(path.dropFirst()) : "不存在")
        }
        let parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
        let query = parts?.percentEncodedQuery.map { "?\($0)" } ?? ""
        return .mac((parts?.percentEncodedPath ?? path) + query)
    }

    /// 这个请求能不能转给 Mac、能不能读没送到的笔迹：打开着的页面（``document``）是 ``library`` 这台自带的页面，
    /// 发请求的也是它自己（``origin``，有的请求不带）。外壳里也打开别的服务和应用的网页，它们借这个协议就能绕过 Mac
    /// 对来源的检查：转过去的请求不带来源，Mac 分不出是谁发的。
    static func trusts(document: URL?, origin: String?, library: String) -> Bool {
        guard let document = document, document.scheme == scheme, document.host.map(self.library) == library else { return false }
        return origin == nil || origin == "\(scheme)://\(library)"
    }

    /// 值得存下来、Mac 不在时也给的：页图和封面。
    static func keeps(_ path: String) -> Bool {
        path.hasPrefix("/api/doc/") || path.hasPrefix("/api/thumb/")
    }

    /// 文档板的一页：哪块白板、原件的第几页（从 0 数）、多少像素宽。
    struct Sheet: Equatable {
        let board: String
        let index: Int
        let width: Int
    }

    /// ``/api/doc/<白板>/<页码>?w=1600&v=2``。别的地址（``…/text``、``…/text-sizes``、暂存的页）是 nil。
    static func sheet(_ path: String) -> Sheet? {
        guard let parts = URLComponents(string: path) else { return nil }
        let names = parts.path.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        guard names.count == 5, names[0].isEmpty, names[1] == "api", names[2] == "doc", names[3] != "stage",
              !names[3].isEmpty, names[3].allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }),
              let index = Int(names[4]), index >= 0
        else { return nil }
        let width = parts.queryItems?.first { $0.name == "w" }?.value.flatMap(Int.init) ?? 1200
        return Sheet(board: names[3], index: index, width: width)
    }

    enum Move: Equatable {
        case allow
        /// 改开自带的页面
        case home
        /// 改从 Mac 载入（例如另一个应用的页面）
        case mac(String)
        /// 从 Mac 下载，交给分享面板
        case download(String)
        /// 别的网页要的，不做
        case refuse
    }

    /// 主页面要去 ``url``：放行，还是换一条路。``from`` 是要去的那个网页：外壳里也打开别的网页，只有自带的页面能借
    /// 这个协议从 Mac 拿东西（见 ``trusts``），不然别的网页能让外壳弹出一次下载。
    static func move(to url: URL, download: Bool, from: URL?, mac: MacAddress) -> Move {
        if url.scheme == scheme {
            guard case let .mac(path) = target(of: url), url.path != "/_app/index" else { return .allow }
            guard trusts(document: from, origin: nil, library: library(mac)) else { return .refuse }
            return !download && path.hasPrefix("/apps/") ? .mac(path) : .download(path)
        }
        // 应用的页面里点「回到白板」：去的是 Mac 上的首页
        if url.scheme == "http", !download, carries(mac), url.path.isEmpty || url.path == "/",
           let host = url.host, library(host) == library(mac.host), (url.port ?? 80) == mac.port
        {
            return .home
        }
        return .allow
    }

    static func type(of file: String) -> String {
        switch (file as NSString).pathExtension.lowercased() {
        case "html": return "text/html; charset=utf-8"
        case "js", "mjs": return "text/javascript; charset=utf-8"
        case "css": return "text/css; charset=utf-8"
        case "json": return "application/json"
        case "svg": return "image/svg+xml"
        case "png": return "image/png"
        case "woff2": return "font/woff2"
        case "wasm": return "application/wasm"
        default: return "application/octet-stream"
        }
    }

    /// 转给 Mac 的请求带哪些头。来源（Origin、Referer）是 App 的地址，Mac 会当成别的网站拒绝。
    static func passes(header: String) -> Bool {
        !["origin", "referer", "host", "content-length", "accept-encoding", "connection"].contains(header.lowercased())
    }

    /// Mac 的回答带回哪些头：内容已经解开了，长度和编码不对。
    static func returns(header: String) -> Bool {
        !["content-encoding", "content-length", "transfer-encoding", "connection"].contains(header.lowercased())
    }

    /// 升级之前网页从哪些地址载入过（``http://<主机名>:<端口>/``）：正在用的那个，和 WebKit 的目录 ``web``
    /// （``Library/WebKit``）里存过东西的每一个。
    ///
    /// 不用 ``WKWebsiteDataStore`` 列的名单：里面没有端口，也没有 ``.local`` 的主机，而 iPad 连的正是它们
    /// （iOS 15.5、18.2 的模拟器里试过）。
    static func oldPages(in web: URL, saved: MacAddress?) -> [URL] {
        var pages: [URL] = []
        let add = { (host: String, port: Int) in
            guard let mac = MacAddress(host: host, port: port == 0 ? 80 : port) else { return }
            let page = mac.url("/")
            if !pages.contains(page) { pages.append(page) }
        }
        // 正在用的那个最先：别处也有的设置以它为准
        if let saved = saved { add(library(saved.host), saved.port) }
        let inside = FileManager.default.enumerator(at: web, includingPropertiesForKeys: nil)
        while let item = inside?.nextObject() as? URL {
            guard let (host, port) = origin(named: item.lastPathComponent)
                ?? (item.lastPathComponent == "origin" ? origin(in: (try? Data(contentsOf: item)) ?? Data()) : nil)
            else { continue }
            add(library(host), port)
        }
        return pages
    }

    /// iOS 15 的目录名和文件名：``http_studio.local_8848``、``http_studio.local_8848.localstorage``。
    private static func origin(named name: String) -> (String, Int)? {
        let parts = name.replacingOccurrences(of: ".localstorage", with: "").components(separatedBy: "_")
        guard parts.count >= 3, parts[0] == "http", let port = Int(parts[parts.count - 1]) else { return nil }
        return (parts[1..<(parts.count - 1)].joined(separator: "_"), port)
    }

    /// iOS 17 起目录名认不出来，里面的 ``origin`` 文件写着：协议、主机名（长度四字节、一字节 1、内容），
    /// 再一字节有没有端口、两字节端口。
    private static func origin(in data: Data) -> (String, Int)? {
        let bytes = [UInt8](data)
        var at = 0
        let text = { () -> String? in
            guard at + 5 <= bytes.count, bytes[at + 1] == 0, bytes[at + 2] == 0, bytes[at + 3] == 0, bytes[at + 4] == 1,
                  at + 5 + Int(bytes[at]) <= bytes.count
            else { return nil }
            let start = at + 5
            at = start + Int(bytes[start - 5])
            return String(decoding: bytes[start..<at], as: UTF8.self)
        }
        guard text() == "http", let host = text(), at < bytes.count else { return nil }
        guard bytes[at] == 1 else { return (host, 0) }
        guard at + 3 <= bytes.count else { return nil }
        return (host, Int(bytes[at + 1]) | Int(bytes[at + 2]) << 8)
    }
}
