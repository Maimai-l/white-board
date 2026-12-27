import Foundation
import Network

/// 用 Bonjour 查找局域网内可以连接的服务（``_whiteboard._tcp``，docs/ipad-shell.md 8.4 节）。
///
/// 主机名和端口直接取自服务的 TXT 记录，不用再解析一次：Mac 端写进去的就是
/// ``xxx.local`` 和实际监听的端口（端口被占用顺延时是顺延后的值）。``source`` 和
/// ``path`` 是服务名和入口路径，白板之外的服务（例如刷题）靠它们区分。
final class MacDiscovery {
    static let serviceType = "_whiteboard._tcp"

    /// 每次结果变化时在主线程调用，按名称排好序。
    var onChange: (([MacAddress]) -> Void)?

    private var browser: NWBrowser?

    func start() {
        stop()
        #if DEBUG
        // 在模拟器里检查时（tools/ipad_offline）：不去找局域网里别人的 Mac
        if UserDefaults.standard.bool(forKey: "shell_no_browse") {
            NSLog("白板外壳：不查找（shell_no_browse）")
            return
        }
        #endif
        let parameters = NWParameters()
        parameters.includePeerToPeer = false
        let browser = NWBrowser(
            for: .bonjourWithTXTRecord(type: MacDiscovery.serviceType, domain: nil),
            using: parameters
        )
        browser.browseResultsChangedHandler = { [weak self] results, _ in
            let macs = results.compactMap(MacDiscovery.address(of:))
                .sorted { ($0.name ?? $0.host) < ($1.name ?? $1.host) }
            DispatchQueue.main.async {
                self?.onChange?(macs)
            }
        }
        browser.stateUpdateHandler = { state in
            if case let .failed(error) = state {
                NSLog("白板外壳：Bonjour 查找失败 %@", String(describing: error))
            }
        }
        browser.start(queue: .main)
        self.browser = browser
    }

    func stop() {
        browser?.cancel()
        browser = nil
    }

    private static func address(of result: NWBrowser.Result) -> MacAddress? {
        guard case let .bonjour(txt) = result.metadata,
              let host = txt["host"],
              let portText = txt["port"],
              let port = Int(portText)
        else {
            return nil
        }
        var name = txt["name"]
        if name == nil || name?.isEmpty == true, case let .service(serviceName, _, _, _) = result.endpoint {
            name = serviceName
        }
        var mac = MacAddress(host: host, port: port, name: name, source: txt["source"], path: txt["path"])
        mac?.library = txt["library"]
        return mac
    }
}

/// 问几台 Mac 现在有没有回音。Bonjour 的记录不能当真：Mac 睡着、突然断电之后还会留上一阵子。
final class ReachabilityProbe {
    private static let limit: TimeInterval = 2.5
    private var session: URLSession?
    private var round = 0

    /// 同时问 ``macs``，第一台应答的交给 ``done``；到时间都没有应答就是 nil。再问一次会顶掉上一次。
    func ask(_ macs: [MacAddress], done: @escaping (MacAddress?) -> Void) {
        cancel()
        let mine = round
        let config = URLSessionConfiguration.ephemeral
        // 按总时长算，包括查 .local 主机名：查不到时系统要等很久才报错
        config.timeoutIntervalForRequest = ReachabilityProbe.limit
        config.timeoutIntervalForResource = ReachabilityProbe.limit
        let session = URLSession(configuration: config)
        self.session = session
        var waiting = macs.count
        for mac in macs {
            // 不是白板的服务没有这个地址，回 404 也说明它在
            session.dataTask(with: mac.url("/ipad/version")) { [weak self] _, response, _ in
                DispatchQueue.main.async {
                    guard let self = self, self.round == mine else { return }
                    waiting -= 1
                    if response is HTTPURLResponse {
                        self.cancel()
                        done(mac)
                    } else if waiting == 0 {
                        self.cancel()
                        done(nil)
                    }
                }
            }.resume()
        }
    }

    func cancel() {
        round += 1
        session?.invalidateAndCancel()
        session = nil
    }
}

/// Mac 上设了「iPad 首页」（白板库的设置里选一个应用）时，打开外壳要进入那个应用：首页会跳到它的地址。
final class HomeProbe: NSObject, URLSessionTaskDelegate {
    private static let limit: TimeInterval = 3

    /// ``done`` 拿到应用的路径（``/apps/<名>/``）；没设、问不到就不调。
    func ask(_ mac: MacAddress, done: @escaping (String) -> Void) {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForResource = HomeProbe.limit
        let session = URLSession(configuration: config, delegate: self, delegateQueue: .main)
        session.dataTask(with: mac.pageURL) { _, response, _ in
            guard let http = response as? HTTPURLResponse, (300..<400).contains(http.statusCode),
                  let place = http.value(forHTTPHeaderField: "Location"), place.hasPrefix("/apps/"),
                  let path = MacAddress.cleanPath(place)
            else { return }
            done(path)
        }.resume()
        session.finishTasksAndInvalidate()
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
    ) {
        completionHandler(nil) // 只看它要跳到哪里
    }
}

/// 启动时和回到前台时问一下 Mac：它带的外壳是不是比自己新（docs/ipad-shell.md 8.3 节）。
final class UpdateChecker {
    /// 自动安装没成功后，用户在提示里点了「稍后」：本次运行期间不再提示。
    private var declined = false
    private var inFlight = false

    /// ``found`` 拿到 Mac 带的外壳的版本号和构建号（旧版 Mac 不报构建号时为 nil）。
    func check(_ mac: MacAddress, found: @escaping (String, String?) -> Void) {
        guard !declined, !inFlight else { return }
        inFlight = true
        // 带上自己的构建号和源码指纹，要不要更新由 Mac 定：Mac 跟着 Sparkle 自动更新，
        // 以后改判断规则不用先重装外壳（2026-12-13，用户的旧外壳就卡在这里）
        let request = URLRequest(
            url: mac.url("/ipad/version?build=\(ShellVersion.build)&rev=\(ShellVersion.revision)"),
            cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: 5
        )
        URLSession.shared.dataTask(with: request) { [weak self] data, _, _ in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.inFlight = false
                guard !self.declined,
                      let data = data,
                      let info = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                      info["ipa"] as? Bool == true,
                      let version = info["version"] as? String,
                      (info["update"] as? Bool) ?? ShellVersion.offers(
                          version: version,
                          build: info["build"] as? String,
                          revision: info["rev"] as? String
                      )
                else {
                    return
                }
                found(version, info["build"] as? String)
            }
        }.resume()
    }

    func decline() {
        declined = true
    }
}
