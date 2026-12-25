// 小测试 App：每个未知数一段，结果显示在屏幕上，一个按钮拷贝全部。
import UIKit
import WebKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let home = Home()

    func application(
        _ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        // 窗口在分发之前先把每个触摸事件交出去，和正式外壳一样（PencilCapture.swift）
        let window = ShellWindow(frame: UIScreen.main.bounds)
        window.rootViewController = home
        window.makeKeyAndVisible()
        self.window = window
        return true
    }

    /// 5：别的 App 用「拷贝到白板测试」交来的文件，系统已经放进 Documents/Inbox。
    func application(_ app: UIApplication, open url: URL, options: [UIApplication.OpenURLOptionsKey: Any] = [:]) -> Bool {
        do {
            let data = try Data(contentsOf: url)
            let isPDF = data.starts(with: Data("%PDF".utf8)) ? "是 PDF" : "不是 PDF"
            home.received("\(now()) \(url.lastPathComponent)，\(data.count) 字节，\(isPDF)")
        } catch { home.received("\(now()) \(url.lastPathComponent)：读不出，\(error.localizedDescription)") }
        return true
    }
}

final class Home: UIViewController {
    private let output = UITextView()
    private let stack = UIStackView()
    private let loopback = Loopback()
    private lazy var checks = Checks(parent: view, loopback: loopback)
    private var results: [String: String] = UserDefaults.standard.dictionary(forKey: "results") as? [String: String] ?? [:]
    private let order = [
        "一 覆盖安装", "二 存在哪里", "三 从 App 加载 手写", "三 从 App 加载 自动画", "三 从本机小服务加载 手写",
        "三 从本机小服务加载 自动画", "四 搬没发出去的笔迹", "五 收到的文件", "附 自定义协议的其他功能",
    ]

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        let title = UILabel()
        title.text = "白板测试　构建 \(buildNumber)"
        title.font = .boldSystemFont(ofSize: 28)
        output.isEditable = false
        output.font = .monospacedSystemFont(ofSize: 14, weight: .regular)
        output.accessibilityIdentifier = "output"
        stack.axis = .vertical
        stack.spacing = 10
        stack.addArrangedSubview(title)
        button("写字，从 App 加载") { [weak self] _ in self?.write("三 从 App 加载", ownOrigin) }
        button("写字，从本机小服务加载") { [weak self] _ in self?.write("三 从本机小服务加载", loopbackOrigin) }
        button("搬没发出去的笔迹") { [weak self] button in
            guard let self = self else { return }
            button.isEnabled = false
            self.show("四 搬没发出去的笔迹", "正在跑…")
            Task { self.show("四 搬没发出去的笔迹", await self.checks.move()); button.isEnabled = true }
        }
        button("拷贝全部结果") { [weak self] button in
            guard let self = self else { return }
            UIPasteboard.general.string = self.text
            button.setTitle("拷贝全部结果　已拷贝", for: .normal)
        }
        stack.addArrangedSubview(output)
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        let area = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: area.topAnchor, constant: 16),
            stack.bottomAnchor.constraint(equalTo: area.bottomAnchor, constant: -8),
            stack.leadingAnchor.constraint(equalTo: area.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: area.trailingAnchor, constant: -24),
        ])
        refresh()
        Task {
            show("一 覆盖安装", await checks.survival())
            show("二 存在哪里", await checks.places())
            show("附 自定义协议的其他功能", await checks.extras())
            if environment["WB_AUTO"] != nil { await everything() }
        }
    }

    func received(_ line: String) {
        loadViewIfNeeded()
        show("五 收到的文件", [results["五 收到的文件"], line].compactMap { $0 }.joined(separator: "\n"), stamped: false)
    }

    /// 模拟器里用：不用人点，跑完把结果打出来。
    private func everything() async {
        // WKWebView 里登记 http：看是不是真的崩
        if environment["WB_AUTO"] == "http" { WKWebViewConfiguration().setURLSchemeHandler(OwnScheme(), forURLScheme: "http") }
        show("四 搬没发出去的笔迹", await checks.move())
        // 先跑的那个总要慢一点（App 刚起来），所以两种次序都要跑
        let ways = [("三 从 App 加载", ownOrigin), ("三 从本机小服务加载", loopbackOrigin)]
        for (name, origin) in environment["WB_AUTO"] == "swap" ? ways.reversed() : ways {
            guard let page = write(name, origin) else { continue }
            await page.drawAlone()
            page.dismiss(animated: false)
            try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
        say(text)
        say("OK")
    }

    @discardableResult
    private func write(_ name: String, _ origin: String) -> Write? {
        guard presentedViewController == nil else { return nil }
        let page = Write(origin: origin, loopback: loopback) { [weak self] kind, text in self?.show("\(name) \(kind)", text) }
        page.modalPresentationStyle = .fullScreen
        present(page, animated: false)
        return page
    }

    private func button(_ title: String, _ action: @escaping (UIButton) -> Void) {
        let button = UIButton(configuration: .gray())
        button.setTitle(title, for: .normal)
        button.addAction(UIAction { action($0.sender as! UIButton) }, for: .touchUpInside)
        stack.addArrangedSubview(button)
    }

    /// 结果留到下次打开，所以每段写明是哪个构建、什么时候跑的。
    private func show(_ section: String, _ text: String, stamped: Bool = true) {
        results[section] = stamped ? "\(text)\n（构建 \(buildNumber)，\(now())）" : text
        UserDefaults.standard.set(results, forKey: "results")
        refresh()
    }

    private var text: String {
        let device = "白板测试 构建 \(buildNumber)，iPadOS \(UIDevice.current.systemVersion)，\(model)，\(now())"
        return ([device] + order.compactMap { name in results[name].map { "\n【\(name)】\n\($0)" } }).joined(separator: "\n")
    }

    private var model: String {
        var info = utsname()
        uname(&info)
        return withUnsafeBytes(of: &info.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }

    private func refresh() { output.text = text }
}
