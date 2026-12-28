import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let shell = ShellViewController()

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        // 窗口在分发之前先把每个触摸事件交给外壳的 Pencil 采集
        let window = ShellWindow(frame: UIScreen.main.bounds)
        window.tracker = shell.tracker
        window.rootViewController = shell
        window.makeKeyAndVisible()
        self.window = window
        ShellSettings.publishVersion()
        // 由安装页的「打开外壳」启动时，系统随后会调 application(_:open:options:)，
        // 在那里连接；这里不再先去连保存的地址
        if launchOptions?[.url] == nil {
            shell.start()
        }
        return true
    }

    /// ``whiteboard-shell://connect?host=<主机名>.local&port=<端口>``：保存地址并连接。
    /// 带着 ``&pair=<密语>`` 时和它配对（二维码用系统相机打开的网页里点「在白板 App 中打开」）。
    /// ``whiteboard-shell://open?source=<服务名>``：改用这个来源，重新查找。
    func application(
        _ app: UIApplication,
        open url: URL,
        options: [UIApplication.OpenURLOptionsKey: Any] = [:]
    ) -> Bool {
        if url.scheme == "whiteboard-shell", url.host == "open" {
            let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
            let source = items.first(where: { $0.name == "source" })?.value
            ShellSettings.setWantedSource(source.flatMap(MacAddress.cleanSource))
            shell.rediscover()
            return true
        }
        guard let mac = MacAddress(connectURL: url) else {
            shell.startIfIdle()
            return false
        }
        if let code = PairCode(url) {
            shell.pair(code)
        } else {
            shell.connect(to: mac)
        }
        return true
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        shell.didEnterBackground()
    }

    func applicationWillEnterForeground(_ application: UIApplication) {
        shell.didEnterForeground()
    }
}
