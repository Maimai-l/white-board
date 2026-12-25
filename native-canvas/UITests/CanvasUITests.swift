import XCTest

/// 像用户一样在模拟器里用一遍：写字、拖动、打开、翻页，看屏幕上的样子。
final class CanvasUITests: XCTestCase {
    var app: XCUIApplication!
    var canvas: XCUIElement { app.otherElements["canvas"] }
    var title: String { app.staticTexts["title"].label }

    override func setUp() {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .landscapeLeft
    }

    func launch(_ arguments: String...) {
        app = XCUIApplication()
        app.launchArguments = arguments
        app.launch()
        XCTAssertTrue(canvas.waitForExistence(timeout: 30))
    }

    func wait(_ what: String, seconds: Double = 20, for condition: () -> Bool) {
        let limit = Date(timeIntervalSinceNow: seconds)
        while !condition() {
            if Date() > limit { return XCTFail("等了 \(seconds) 秒：\(what)") }
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.1))
        }
    }

    func keep(_ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// 画布里某处的颜色，(x, y) 是 0 到 1。
    func color(_ x: Double, _ y: Double) -> [Int] {
        let image = canvas.screenshot().image.cgImage!
        var bytes = [UInt8](repeating: 0, count: 4)
        let context = CGContext(data: &bytes, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4,
                                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        let width = Double(image.width), height = Double(image.height)
        context.draw(image, in: CGRect(x: -(x * width).rounded(.down), y: -((1 - y) * height).rounded(.down), width: width, height: height))
        return bytes[0..<3].map(Int.init)
    }

    func isDark(_ x: Double, _ y: Double) -> Bool { color(x, y).allSatisfy { $0 < 90 } }

    func drag(_ from: CGVector, _ to: CGVector) {
        canvas.coordinate(withNormalizedOffset: from)
            .press(forDuration: 0.05, thenDragTo: canvas.coordinate(withNormalizedOffset: to), withVelocity: .slow, thenHoldForDuration: 0.1)
    }

    func testAStrokeStaysWhereItWasWritten() {
        launch("-blank", "-finger-writes")
        XCTAssertEqual(title, "空白白板")
        XCTAssertFalse(isDark(0.5, 0.5))
        drag(CGVector(dx: 0.2, dy: 0.5), CGVector(dx: 0.8, dy: 0.5))
        var seen: [[Int]] = []
        wait("写的线显示出来") {
            seen = [0.3, 0.5, 0.7].map { color($0, 0.5) }
            return seen.allSatisfy { $0.allSatisfy { $0 < 90 } }
        }
        print("线上的颜色 \(seen)")
        XCTAssertEqual(title, "空白白板 1 笔")
        keep("写了一笔")
    }

    func testAFingerDragsTheBoardAndDoesNotWrite() {
        launch()
        wait("自带的笔迹打开") { title == "写满笔迹 5000 笔" }
        keep("写满笔迹")
        let before = canvas.screenshot().pngRepresentation
        drag(CGVector(dx: 0.7, dy: 0.7), CGVector(dx: 0.4, dy: 0.5))
        wait("画面动了") { canvas.screenshot().pngRepresentation != before }
        XCTAssertEqual(title, "写满笔迹 5000 笔")
        keep("拖动之后")
    }

    func testTurningThePagesOfTheSamplePaper() {
        launch()
        app.buttons["打开"].tap()
        app.buttons["40 页论文"].tap()
        wait("论文打开") { title == "40 页论文 1 / 40" }
        // 第一页顶上「Page 1」的 P：从左边 48 pt、上面 40 到 70 pt（页宽 595 pt）
        wait("第一页画出来") { stride(from: 0.08, to: 0.1, by: 0.002).contains { isDark($0, 0.09) } }
        keep("论文第一页")
        // 横屏时一页比屏幕高一倍多，一次划不完
        wait("一直往上划，翻到第三页") {
            canvas.swipeUp(velocity: .fast)
            return title.hasPrefix("40 页论文 3 /")
        }
        canvas.pinch(withScale: 2.5, velocity: 2)
        keep("放大")
    }

    func testChoosingAFile() {
        launch()
        app.buttons["打开"].tap()
        app.buttons["从文件选取 PDF…"].tap()
        // 系统的选取界面在另一个进程里，按它盖住画布判断
        wait("选取文件的界面出来") { !canvas.isHittable }
        keep("选取文件")
    }

    /// 自动写字、拖动、缩放、翻页各几秒，把数字留在结果里。只记录，不按快慢判对错：CI 的机器忙闲不一。
    func testMeasuringEachAction() {
        launch("-replay")
        wait("四个动作都做完", seconds: 90) { ((canvas.value as? String) ?? "").contains("翻页") }
        let numbers = canvas.value as! String
        XCTAssertEqual(numbers.split(separator: "\n").count, 4)
        let text = XCTAttachment(string: numbers)
        text.name = "数字"
        text.lifetime = .keepAlways
        add(text)
        print("模拟器量到的\n\(numbers)")
        keep("量完")
    }
}
