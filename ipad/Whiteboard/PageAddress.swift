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

    static func home(_ mac: MacAddress) -> URL {
        URL(string: "\(scheme)://\(library(mac.host))/?role=ipad")!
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

    /// 值得存下来、Mac 不在时也给的：页图和封面。
    static func keeps(_ path: String) -> Bool {
        path.hasPrefix("/api/doc/") || path.hasPrefix("/api/thumb/")
    }

    enum Move: Equatable {
        case allow
        /// 改开自带的页面
        case home
        /// 改从 Mac 载入（例如另一个应用的页面）
        case mac(String)
        /// 从 Mac 下载，交给分享面板
        case download(String)
    }

    /// 主页面要去 ``url``：放行，还是换一条路。
    static func move(to url: URL, download: Bool, mac: MacAddress) -> Move {
        if url.scheme == scheme {
            guard case let .mac(path) = target(of: url), url.path != "/_app/index" else { return .allow }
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

    /// 升级之前网页在哪些地址下存过东西：每个主机名配上可能用过的端口。系统只说得出主机名，端口从默认的往后数
    /// （端口被占用时 Mac 应用往后挪，whiteboard/runner.py），再加上存着的那个。
    static func oldPages(hosts: [String], saved: MacAddress?) -> [URL] {
        var pages: [URL] = []
        let add = { (host: String, port: Int) in
            guard let mac = MacAddress(host: host, port: port) else { return }
            let page = mac.url("/")
            if !pages.contains(page) { pages.append(page) }
        }
        // 正在用的那个最先：别处也有的设置以它为准
        if let saved = saved { add(library(saved.host), saved.port) }
        for host in hosts {
            for port in 8848..<8848 + 20 { add(library(host), port) }
            if let saved = saved { add(library(host), saved.port) }
        }
        return pages
    }
}
