import AVFoundation
import UIKit

/// 和 Mac 配对：扫它显示的二维码，或者输入六位数字。样子见 docs/backlog/032 的「配对」。
final class PairViewController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    /// 要配对的 Mac。扫到的是另一台时换成那一台；没有找到 Mac 时是空的，只能扫。
    private var mac: MacAddress?
    private let origin: (MacAddress) -> String
    private let done: (Paired) -> Void

    private let camera = AVCaptureSession()
    private let cameraQueue = DispatchQueue(label: "whiteboard.camera")
    private var preview: AVCaptureVideoPreviewLayer?
    private let hint = UILabel()
    private let toast = PaddedLabel()
    private let manual = UIButton(type: .system)
    private var entry: CodeEntryView?
    private var busy = false
    private var toastTimer: Timer?

    /// ``origin``：配对之后页面用的主机名。
    init(mac: MacAddress?, origin: @escaping (MacAddress) -> String, done: @escaping (Paired) -> Void) {
        self.mac = mac
        self.origin = origin
        self.done = done
        super.init(nibName: nil, bundle: nil)
        modalPresentationStyle = .fullScreen
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override var prefersStatusBarHidden: Bool { true }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 0.17, green: 0.17, blue: 0.19, alpha: 1)
        layOut()
        askMac()
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            startCamera()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { [weak self] allowed in
                DispatchQueue.main.async { allowed ? self?.startCamera() : self?.withoutCamera(denied: true) }
            }
        default:
            withoutCamera(denied: true)
        }
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        cameraQueue.async { [camera] in camera.stopRunning() }
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        preview?.frame = view.bounds
        let turned: [UIInterfaceOrientation: AVCaptureVideoOrientation] = [
            .portrait: .portrait, .portraitUpsideDown: .portraitUpsideDown,
            .landscapeLeft: .landscapeLeft, .landscapeRight: .landscapeRight,
        ]
        if let now = view.window?.windowScene?.interfaceOrientation, let orientation = turned[now],
           let connection = preview?.connection, connection.isVideoOrientationSupported
        {
            connection.videoOrientation = orientation
        }
    }

    // MARK: - 界面

    private func layOut() {
        let bar = UIView()
        bar.backgroundColor = UIColor(white: 0.08, alpha: 0.62)
        let title = UILabel()
        title.text = "扫描二维码"
        title.font = .systemFont(ofSize: 19, weight: .semibold)
        title.textColor = .white
        hint.text = PairViewController.place
        hint.font = .systemFont(ofSize: 15)
        hint.textColor = UIColor(white: 1, alpha: 0.82)
        let cancel = UIButton(type: .system, primaryAction: UIAction(title: "取消") { [weak self] _ in self?.dismiss(animated: true) })
        cancel.titleLabel?.font = .systemFont(ofSize: 17)
        cancel.tintColor = .white
        manual.addAction(UIAction { [weak self] _ in self?.enterCode() }, for: .touchUpInside)
        manual.setTitle("输入配对码", for: .normal)
        manual.titleLabel?.font = .systemFont(ofSize: 17)
        manual.tintColor = .white
        manual.backgroundColor = UIColor(white: 0.08, alpha: 0.72)
        manual.layer.cornerRadius = 24
        manual.isHidden = mac == nil
        toast.font = .systemFont(ofSize: 16)
        toast.textColor = .white
        toast.backgroundColor = UIColor(white: 0.08, alpha: 0.8)
        toast.layer.cornerRadius = 22
        toast.clipsToBounds = true
        toast.isHidden = true
        let frame = ScanFrame()

        for one in [frame, bar, title, hint, cancel, manual, toast] {
            one.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(one)
        }
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: view.topAnchor),
            bar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            bar.heightAnchor.constraint(equalToConstant: 110),
            title.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            title.topAnchor.constraint(equalTo: view.topAnchor, constant: 30),
            hint.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            hint.topAnchor.constraint(equalTo: view.topAnchor, constant: 60),
            cancel.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 28),
            cancel.topAnchor.constraint(equalTo: view.topAnchor, constant: 33),
            cancel.heightAnchor.constraint(equalToConstant: 44),
            frame.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            frame.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            frame.widthAnchor.constraint(equalToConstant: 320),
            frame.heightAnchor.constraint(equalToConstant: 320),
            toast.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            toast.topAnchor.constraint(equalTo: frame.bottomAnchor, constant: 26),
            toast.heightAnchor.constraint(equalToConstant: 44),
            manual.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            manual.bottomAnchor.constraint(equalTo: view.bottomAnchor, constant: -56),
            manual.widthAnchor.constraint(equalToConstant: 156),
            manual.heightAnchor.constraint(equalToConstant: 48),
        ])
    }

    private static let place = "在 Mac 上点击工具栏中的设备图标"

    private func say(_ text: String) {
        toast.text = text
        toast.isHidden = false
        UIAccessibility.post(notification: .announcement, argument: text)
        toastTimer?.invalidate()
        toastTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: false) { [weak self] _ in self?.toast.isHidden = true }
    }

    // MARK: - 配对

    /// 请 Mac 显示二维码。它没有显示（刚请过、全屏）时说在哪里打开。
    private func askMac() {
        guard let mac = mac else { return }
        PairRequest.ask(mac, as: UIDevice.current.name) { [weak self] answer in
            guard let self = self else { return }
            switch answer {
            case let .success(shown):
                self.hint.text = shown ? "二维码已显示在 \(mac.name ?? mac.host) 上" : PairViewController.place
            case let .failure(why):
                self.failed(why, mac) { [weak self] in self?.askMac() }
            }
        }
    }

    private func claim(_ mac: MacAddress, _ code: String) {
        guard !busy else { return }
        busy = true
        PairRequest.claim(mac, code: code, as: UIDevice.current.name, origin: origin(mac)) { [weak self] answer in
            guard let self = self else { return }
            self.busy = false
            switch answer {
            case let .success(paired):
                self.dismiss(animated: true)
                self.done(paired)
            case .failure(.wrongCode) where self.entry != nil:
                self.entry?.refuse("配对码错误")
            case .failure(.expiredCode) where self.entry != nil:
                self.entry?.refuse("配对码已过期")
            case .failure(.wrongCode), .failure(.expiredCode):
                self.say("二维码已过期")
            case let .failure(why):
                self.entry?.clear()
                self.failed(why, mac) { [weak self] in self?.claim(mac, code) }
            }
        }
    }

    private func failed(_ why: PairRequest.Failure, _ mac: MacAddress, retry: @escaping () -> Void) {
        guard presentedViewController == nil else { return }
        let title: String
        var message: String?
        switch why {
        case .macTooOld: title = "需要更新 Mac 上的白板"
        case .appTooOld: title = "需要更新 iPad App"
        case .macFull: title = "Mac 的储存空间不足"
        default:
            title = "无法连接 \(mac.name ?? mac.host)"
            message = "检查 Wi-Fi 和本地网络权限"
        }
        let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
        if message == nil {
            alert.addAction(UIAlertAction(title: "好", style: .default) { [weak self] _ in self?.dismiss(animated: true) })
        } else {
            alert.addAction(UIAlertAction(title: "取消", style: .cancel))
            alert.addAction(UIAlertAction(title: "前往设置", style: .default) { _ in PairViewController.openSettings() })
            let again = UIAlertAction(title: "重试", style: .default) { _ in retry() }
            alert.addAction(again)
            alert.preferredAction = again
        }
        present(alert, animated: true)
    }

    private static func openSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }

    // MARK: - 输入配对码

    private func enterCode(cameraDenied: Bool = false) {
        guard entry == nil, mac != nil else { return }
        let entry = CodeEntryView(settings: cameraDenied ? PairViewController.openSettings : nil)
        entry.onCode = { [weak self] code in
            guard let self = self, let mac = self.mac else { return }
            self.claim(mac, code)
        }
        entry.onClose = { [weak self] in
            self?.entry?.removeFromSuperview()
            self?.entry = nil
            if cameraDenied { self?.dismiss(animated: true) } // 没有相机，后面是空的
        }
        entry.frame = view.bounds
        entry.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(entry)
        self.entry = entry
        entry.start()
    }

    // MARK: - 相机

    private func withoutCamera(denied: Bool) {
        if mac != nil {
            enterCode(cameraDenied: denied)
        } else {
            say("无法使用相机")
        }
    }

    private func startCamera() {
        guard let device = AVCaptureDevice.default(for: .video) else {
            NSLog("白板外壳：PairViewController 没有相机")
            return withoutCamera(denied: false)
        }
        do {
            let input = try AVCaptureDeviceInput(device: device)
            let output = AVCaptureMetadataOutput()
            guard camera.canAddInput(input), camera.canAddOutput(output) else { throw CocoaError(.featureUnsupported) }
            camera.addInput(input)
            camera.addOutput(output)
            output.setMetadataObjectsDelegate(self, queue: .main)
            output.metadataObjectTypes = [.qr]
        } catch {
            NSLog("白板外壳：PairViewController 相机打不开 %@", String(describing: error))
            return withoutCamera(denied: false)
        }
        let layer = AVCaptureVideoPreviewLayer(session: camera)
        layer.videoGravity = .resizeAspectFill
        layer.frame = view.bounds
        view.layer.insertSublayer(layer, at: 0)
        preview = layer
        view.setNeedsLayout()
        cameraQueue.async { [camera] in camera.startRunning() }
    }

    func metadataOutput(
        _ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection
    ) {
        guard !busy, entry == nil, presentedViewController == nil,
              let text = objects.compactMap({ ($0 as? AVMetadataMachineReadableCodeObject)?.stringValue }).first
        else { return }
        guard let code = URL(string: text).flatMap(PairCode.init) else {
            if toast.isHidden { say("无法识别此二维码") }
            return
        }
        if toast.isHidden { claim(code.mac, code.secret) } // 刚说过它过期了的，等一下再试
    }
}

/// 取景框的四个角。
private final class ScanFrame: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        isUserInteractionEnabled = false
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func draw(_ rect: CGRect) {
        let (box, radius, arm) = (bounds.insetBy(dx: 2, dy: 2), CGFloat(20), CGFloat(42))
        UIColor.white.setStroke()
        for (x, y, dx, dy) in [
            (box.minX, box.minY, CGFloat(1), CGFloat(1)), (box.maxX, box.minY, -1, 1),
            (box.minX, box.maxY, 1, -1), (box.maxX, box.maxY, -1, -1),
        ] {
            let corner = UIBezierPath()
            corner.lineWidth = 4
            corner.move(to: CGPoint(x: x, y: y + dy * arm))
            corner.addLine(to: CGPoint(x: x, y: y + dy * radius))
            corner.addQuadCurve(to: CGPoint(x: x + dx * radius, y: y), controlPoint: CGPoint(x: x, y: y))
            corner.addLine(to: CGPoint(x: x + dx * arm, y: y))
            corner.stroke()
        }
    }
}

private final class PaddedLabel: UILabel {
    override var intrinsicContentSize: CGSize {
        let size = super.intrinsicContentSize
        return CGSize(width: size.width + 40, height: size.height + 22)
    }

    override func drawText(in rect: CGRect) {
        super.drawText(in: rect.insetBy(dx: 20, dy: 0))
    }
}

/// 六位配对码。满六位就送出去，不用再点。
private final class CodeEntryView: UIView, UITextFieldDelegate {
    var onCode: ((String) -> Void)?
    var onClose: (() -> Void)?

    private let field = UITextField()
    private let boxes = (0 ..< 6).map { _ in UILabel() }
    private let problem = UILabel()
    private let settings: (() -> Void)?

    init(settings: (() -> Void)?) {
        self.settings = settings
        super.init(frame: .zero)
        backgroundColor = UIColor(white: 0, alpha: 0.35)
        let card = UIView()
        card.backgroundColor = .systemGroupedBackground
        card.layer.cornerRadius = 18
        card.accessibilityViewIsModal = true
        let title = UILabel()
        title.text = "输入配对码"
        title.font = .systemFont(ofSize: 20, weight: .bold)
        let hint = UILabel()
        hint.text = "Mac 上显示的 6 位数字"
        hint.font = .systemFont(ofSize: 15)
        hint.textColor = .secondaryLabel
        problem.font = .systemFont(ofSize: 15)
        problem.textColor = .systemRed
        problem.isHidden = true

        let digits = UIStackView(arrangedSubviews: boxes)
        digits.spacing = 8
        digits.setCustomSpacing(22, after: boxes[2])
        digits.isAccessibilityElement = false
        for box in boxes {
            box.font = .systemFont(ofSize: 26, weight: .semibold)
            box.textAlignment = .center
            box.backgroundColor = .secondarySystemGroupedBackground
            box.layer.cornerRadius = 10
            box.layer.masksToBounds = true
            box.widthAnchor.constraint(equalToConstant: 46).isActive = true
            box.heightAnchor.constraint(equalToConstant: 58).isActive = true
        }
        // 真正收字的是盖在六个格子上面、看不见的输入框
        field.keyboardType = .numberPad
        field.textContentType = .oneTimeCode
        field.textColor = .clear
        field.tintColor = .clear
        field.delegate = self
        field.accessibilityLabel = "配对码"
        field.addAction(UIAction { [weak self] _ in self?.typed() }, for: .editingChanged)

        let stack = UIStackView(arrangedSubviews: [title, hint, digits, problem])
        stack.axis = .vertical
        stack.alignment = .center
        stack.spacing = 4
        stack.setCustomSpacing(20, after: hint)
        stack.setCustomSpacing(14, after: digits)
        if settings != nil {
            let button = UIButton(type: .system, primaryAction: UIAction(title: "开启相机权限") { [weak self] _ in self?.settings?() })
            button.titleLabel?.font = .systemFont(ofSize: 16)
            button.heightAnchor.constraint(equalToConstant: 44).isActive = true
            stack.setCustomSpacing(18, after: problem)
            stack.addArrangedSubview(button)
        }
        for (one, parent) in [(card, self), (stack, card), (field, card)] as [(UIView, UIView)] {
            one.translatesAutoresizingMaskIntoConstraints = false
            parent.addSubview(one)
        }
        NSLayoutConstraint.activate([
            card.centerXAnchor.constraint(equalTo: centerXAnchor),
            card.topAnchor.constraint(equalTo: topAnchor, constant: 110),
            card.widthAnchor.constraint(equalToConstant: 380),
            stack.topAnchor.constraint(equalTo: card.topAnchor, constant: 26),
            stack.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -24),
            stack.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -24),
            field.topAnchor.constraint(equalTo: digits.topAnchor),
            field.bottomAnchor.constraint(equalTo: digits.bottomAnchor),
            field.leadingAnchor.constraint(equalTo: digits.leadingAnchor),
            field.trailingAnchor.constraint(equalTo: digits.trailingAnchor),
        ])
        let away = UITapGestureRecognizer(target: self, action: #selector(tapped(_:)))
        addGestureRecognizer(away)
        show()
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func start() {
        field.becomeFirstResponder()
    }

    func refuse(_ why: String) {
        problem.text = why
        problem.isHidden = false
        UIAccessibility.post(notification: .announcement, argument: why)
        clear()
    }

    func clear() {
        field.text = ""
        show()
    }

    /// 点卡片外面就收起来。
    @objc private func tapped(_ tap: UITapGestureRecognizer) {
        guard let card = subviews.first, !card.frame.contains(tap.location(in: self)) else { return }
        endEditing(true)
        onClose?()
    }

    private func typed() {
        let digits = (field.text ?? "").filter { $0.isASCII && $0.isNumber }.prefix(6)
        field.text = String(digits)
        if !digits.isEmpty { problem.isHidden = true }
        show()
        if digits.count == 6 { onCode?(String(digits)) }
    }

    private func show() {
        let digits = Array(field.text ?? "")
        for (index, box) in boxes.enumerated() {
            box.text = index < digits.count ? String(digits[index]) : ""
            let now = index == digits.count
            box.layer.borderWidth = now ? 2 : 1
            box.layer.borderColor = (now ? UIColor.systemBlue : UIColor.systemGray4).cgColor
        }
    }
}
