import CanvasCore
import CanvasRender
import UIKit
import UniformTypeIdentifiers

/// 顶上一条工具，下面全是画布。工具条不盖在画布上：盖住就不能直接送到屏幕了。
final class ViewController: UIViewController, UIDocumentPickerDelegate {
    // 颜色、粗细和每支笔的默认值同网页（whiteboard/web/static/js/tools-state.js；马克笔和荧光笔照笔具盘的）
    static let colors: [(name: String, value: UInt32)] = [
        ("黑色", 0x1c1c1e), ("灰色", 0x8e8e93), ("蓝色", 0x157efa), ("红色", 0xff3b30),
        ("绿色", 0x34c759), ("橙色", 0xff9500), ("黄色", 0xfed031), ("紫色", 0xaf52de),
    ]
    static let widths: [(name: String, value: Double)] = [("极细", 1.5), ("细", 3), ("中", 5), ("粗", 8), ("极粗", 13)]
    static let tools: [(name: String, value: Tool)] = [("钢笔", .pen), ("马克笔", .marker), ("荧光笔", .highlighter)]
    static let numbersKey = "showsNumbers"

    private var inks = [
        CanvasView.Ink(tool: .pen, color: 0x1c1c1e, width: 3),
        CanvasView.Ink(tool: .marker, color: 0x157efa, width: 1.5),
        CanvasView.Ink(tool: .highlighter, color: 0xfed031, width: 5),
    ]
    private var canvasView: CanvasView?
    private var replay: Replay?
    private var lag: Lag?

    private let openButton = UIButton(type: .system)
    private let toolPicker = UISegmentedControl(items: ViewController.tools.map(\.name))
    private let colorButton = UIButton(type: .system)
    private let widthButton = UIButton(type: .system)
    private let numbersButton = UIButton(type: .system)
    private let numbers = NumbersView()

    override var prefersStatusBarHidden: Bool { true }
    // 从屏幕边上写起时，第一下不要被系统当成手势
    override var preferredScreenEdgesDeferringSystemGestures: UIRectEdge { .all }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        buildBar()
        do {
            let canvasView = CanvasView(gpu: try GPU())
            self.canvasView = canvasView
            canvasView.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(canvasView)
            NSLayoutConstraint.activate([
                canvasView.topAnchor.constraint(equalTo: bar.bottomAnchor),
                canvasView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
                canvasView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
                canvasView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            ])
        } catch {
            NSLog("ViewController.viewDidLoad 画布起不来：%@", String(describing: error))
        }
        pick(0)
        openSample(.board)
        Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.showNumbers() }

        let arguments = ProcessInfo.processInfo.arguments
        canvasView?.fingerWrites = arguments.contains("-finger-writes")
        if arguments.contains("-blank") { openSample(.blank) }
        if arguments.contains("-paper") { openSample(.paper) }
        if arguments.contains("-lag"), let canvasView = canvasView { lag = Lag(canvasView) }
        if arguments.contains("-replay"), let canvasView = canvasView {
            replay = Replay(canvasView) { [weak self] in self?.openSample($0) }
        }
    }

    // MARK: - 工具条

    private let bar = UIStackView()

    private func buildBar() {
        toolPicker.addAction(UIAction { [weak self] _ in
            guard let self = self else { return }
            self.pick(self.toolPicker.selectedSegmentIndex)
        }, for: .valueChanged)
        openButton.setTitle("打开", for: .normal)
        openButton.menu = UIMenu(children: [
            UIAction(title: "空白白板") { [weak self] _ in self?.openSample(.blank) },
            UIAction(title: "写满笔迹") { [weak self] _ in self?.openSample(.board) },
            UIAction(title: "40 页论文") { [weak self] _ in self?.openSample(.paper) },
            UIAction(title: "从文件选取 PDF…") { [weak self] _ in self?.choose() },
        ])
        widthButton.setTitle("粗细", for: .normal)
        colorButton.accessibilityLabel = "颜色"
        for button in [openButton, colorButton, widthButton] { button.showsMenuAsPrimaryAction = true }
        numbersButton.setTitle("性能数据", for: .normal)
        numbersButton.addAction(UIAction { [weak self] _ in
            guard let self = self else { return }
            UserDefaults.standard.set(self.numbers.isHidden, forKey: ViewController.numbersKey)
            self.numbers.isHidden.toggle()
        }, for: .touchUpInside)
        UserDefaults.standard.register(defaults: [ViewController.numbersKey: true])
        numbers.isHidden = !UserDefaults.standard.bool(forKey: ViewController.numbersKey)

        let space = UIView()
        space.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let row = UIStackView(arrangedSubviews: [openButton, toolPicker, colorButton, widthButton, space, numbersButton])
        row.spacing = 20
        row.alignment = .center
        row.heightAnchor.constraint(equalToConstant: 48).isActive = true
        bar.axis = .vertical
        bar.addArrangedSubview(row)
        bar.addArrangedSubview(numbers)
        bar.isLayoutMarginsRelativeArrangement = true
        bar.directionalLayoutMargins = NSDirectionalEdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 16)
        bar.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(bar)
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            bar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
    }

    /// 换到第几支笔；颜色和粗细各笔记各的。
    private func pick(_ index: Int, change: (inout CanvasView.Ink) -> Void = { _ in }) {
        change(&inks[index])
        let ink = inks[index]
        toolPicker.selectedSegmentIndex = index
        canvasView?.ink = ink
        colorButton.setImage(ViewController.dot(ink.color), for: .normal)
        colorButton.menu = UIMenu(children: ViewController.colors.map { color in
            UIAction(title: color.name, image: ViewController.dot(color.value), state: color.value == ink.color ? .on : .off) { [weak self] _ in
                self?.pick(index) { $0.color = color.value }
            }
        })
        widthButton.menu = UIMenu(children: ViewController.widths.map { width in
            UIAction(title: width.name, state: width.value == ink.width ? .on : .off) { [weak self] _ in
                self?.pick(index) { $0.width = width.value }
            }
        })
    }

    private static func dot(_ color: UInt32) -> UIImage {
        let size = CGSize(width: 24, height: 24)
        return UIGraphicsImageRenderer(size: size).image { _ in
            UIColor(red: CGFloat(color >> 16 & 255) / 255, green: CGFloat(color >> 8 & 255) / 255, blue: CGFloat(color & 255) / 255, alpha: 1).setFill()
            UIBezierPath(ovalIn: CGRect(origin: .zero, size: size)).fill()
        }.withRenderingMode(.alwaysOriginal)
    }

    // MARK: - 打开

    enum Sample { case blank, board, paper }

    private var name = ""

    func openSample(_ sample: Sample) {
        switch sample {
        case .blank:
            canvasView?.showBoard([])
            name = "空白白板"
        case .board:
            guard let url = Bundle.main.url(forResource: "写满笔迹", withExtension: "ink") else { return failed("写满笔迹", GPUError(description: "App 里没带")) }
            do {
                canvasView?.showBoard(try InkFile.read(Data(contentsOf: url)))
                name = "写满笔迹"
            } catch {
                failed("写满笔迹", error)
            }
        case .paper:
            guard let url = Bundle.main.url(forResource: "40 页论文", withExtension: "pdf") else { return failed("40 页论文", GPUError(description: "App 里没带")) }
            open(url)
        }
        showNumbers()
    }

    func open(_ url: URL) {
        guard let canvasView = canvasView else { return }
        view.layoutIfNeeded() // 刚启动时画布还没有大小，铺满页宽要用
        do {
            canvasView.showDocument(try Document(url, gpu: canvasView.canvas.gpu))
            name = url.deletingPathExtension().lastPathComponent
            showNumbers()
        } catch {
            failed(url.lastPathComponent, error)
        }
    }

    private func failed(_ name: String, _ error: Error) {
        NSLog("ViewController.open 打不开 %@：%@", name, String(describing: error))
        let alert = UIAlertController(title: "无法打开 \(name)", message: nil, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "好", style: .default))
        present(alert, animated: true)
    }

    private func choose() {
        let picker = UIDocumentPickerViewController(forOpeningContentTypes: [.pdf], asCopy: true)
        picker.delegate = self
        present(picker, animated: true)
    }

    func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        if let url = urls.first { open(url) }
    }

    // MARK: - 数字

    private func showNumbers() {
        guard let canvasView = canvasView, !numbers.isHidden else { return }
        var title = name
        if let pages = canvasView.canvas.document?.pages {
            title += " \(pages.current(canvasView.canvas.view.visible(canvasView.size)) + 1) / \(pages.boxes.count)"
        } else if canvasView.canvas.ink.count > 0 {
            title += " \(canvasView.canvas.ink.count) 笔"
        }
        numbers.show(title, canvasView.meter)
    }

    override func didReceiveMemoryWarning() {
        super.didReceiveMemoryWarning()
        NSLog("ViewController 内存警告，用着 %d MB", NumbersView.memory() >> 20)
    }
}
