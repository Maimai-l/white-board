import XCTest

@testable import CanvasCore

final class ViewTests: XCTestCase {
    func testScreenAndBoardCoordinatesGoBothWays() {
        let view = Viewport(scale: 2.5, offset: Point(-30, 12))
        for p in [Point(0, 0), Point(118, -7.25), Point(-4000, 9000)] {
            let back = view.toWorld(view.toScreen(p))
            XCTAssertEqual(back.x, p.x, accuracy: 1e-9)
            XCTAssertEqual(back.y, p.y, accuracy: 1e-9)
        }
        XCTAssertEqual(view.toScreen(Point(10, 10)), Point(-5, 37))
    }

    func testThePlaceUnderTheFingersStaysPutWhileZooming() {
        var view = Viewport(scale: 1, offset: Point(20, 40))
        let at = Point(300, 200), under = view.toWorld(at)
        for factor in [1.3, 0.2, 9, 100, 0.0001] {
            view.zoom(by: factor, at: at)
            XCTAssertEqual(view.toWorld(at).x, under.x, accuracy: 1e-6)
            XCTAssertEqual(view.toWorld(at).y, under.y, accuracy: 1e-6)
        }
        XCTAssertEqual(view.scale, Viewport.minScale)
    }

    func testPagesFillTheWidthAndStopAtTheEnds() {
        let pages = Box(0, 0, 600, 5000), size = Point(1200, 800)
        var view = Viewport()
        view.fitWidth(pages, size)
        XCTAssertEqual(view.visible(size), Box(0, 0, 600, 400))
        view.offset.y += 10000
        view.clamp(to: pages, size)
        XCTAssertEqual(view.toScreen(Point(0, 0)).y, 80)
        view.offset.y -= 100_000
        view.clamp(to: pages, size)
        XCTAssertEqual(view.toScreen(Point(0, 5000)).y, 720)
        view.zoom(by: 0.5, at: Point(0, 0))
        view.clamp(to: pages, size)
        XCTAssertEqual(view.toScreen(Point(0, 0)).x, 300, "比屏幕窄时居中")
    }

    func testOneFingerDragsAndTwoFingersZoom() {
        var view = Viewport(), hand = Gesture()
        hand.down(1, at: Point(100, 100))
        hand.move([(1, Point(130, 90))], time: 0, view: &view)
        XCTAssertEqual(view.offset, Point(30, -10))
        hand.down(2, at: Point(230, 90))
        XCTAssertEqual(view.offset, Point(30, -10), "第二根手指落下时画面不跳")
        hand.move([(1, Point(80, 90)), (2, Point(280, 90))], time: 0.01, view: &view)
        XCTAssertEqual(view.scale, 2, accuracy: 1e-12)
        XCTAssertEqual(view.toWorld(Point(180, 90)).x, 150, accuracy: 1e-9)
        XCTAssertNil(hand.up(2, time: 0.02))
        hand.move([(1, Point(90, 90))], time: 0.03, view: &view)
        XCTAssertEqual(view.scale, 2, "剩一根手指只拖动")
    }

    func testAQuickLiftGlidesAndASlowOneDoesNot() throws {
        func flick(_ step: Double) -> Point? {
            var view = Viewport(), hand = Gesture()
            hand.down(1, at: Point(0, 0))
            for i in 1...10 { hand.move([(1, Point(0, step * Double(i)))], time: Double(i) / 60, view: &view) }
            return hand.up(1, time: 10.0 / 60)
        }
        XCTAssertNil(flick(2))
        var glide = Glide(try XCTUnwrap(flick(20)))
        var far = 0.0, frames = 0
        while let by = glide.step(1.0 / 60) {
            far += by.y
            frames += 1
            XCTAssertLessThan(frames, 600)
        }
        XCTAssertGreaterThan(far, 200)
        XCTAssertEqual(try XCTUnwrap(flick(500)).y, Gesture.maxSpeed, accuracy: 1e-6)
    }

    func testAPenLandingTakesBackWhatThePalmDragged() {
        var view = Viewport(), hand = Gesture()
        hand.down(1, at: Point(0, 0))
        hand.move([(1, Point(9, 4))], time: 0, view: &view)
        hand.cancel(view: &view)
        XCTAssertEqual(view, Viewport())
        XCTAssertFalse(hand.active)
    }
}

final class PassesTests: XCTestCase {
    func testStrokesThatTouchKeepTheirOrderAndNeverShareAChannel() {
        var random = SystemRandomNumberGenerator()
        for _ in 0..<200 {
            let boxes = (0..<60).map { _ in
                Box(.random(in: -40...500, using: &random), .random(in: -40...500, using: &random),
                    .random(in: 1...150, using: &random), .random(in: 1...150, using: &random))
            }
            // 三分之一是荧光笔：要几个通道，还要读底下的颜色
            let items = boxes.enumerated().map { i, box in
                Item(Cells(box, in: Point(512, 512)), channels: i % 3 == 0 ? 1 + i % 4 : 1, reads: i % 3 == 0)
            }
            let slots = Passes.plan(items)
            for (item, slot) in zip(items, slots) { XCTAssertEqual(Set(slot.channels).count, item.channels) }
            for i in boxes.indices {
                for j in 0..<i where boxes[i].meets(boxes[j]) && boxes[i].joined(boxes[j]).meets(Box(0, 0, 512, 512)) {
                    XCTAssertGreaterThanOrEqual(slots[i].pass, slots[j].pass)
                    if slots[i].pass == slots[j].pass {
                        XCTAssertFalse(items[i].reads, "要读的颜色还没画完")
                        XCTAssertTrue(Set(slots[i].channels).isDisjoint(with: slots[j].channels))
                    }
                }
            }
        }
    }

    func testStrokesApartGoInOnePass() {
        let apart = (0..<64).map { Item(Cells(Box(Double($0 % 8) * 64 + 2, Double($0 / 8) * 64 + 2, 20, 20), in: Point(512, 512)), reads: true) }
        XCTAssertEqual(Set(Passes.plan(apart).map(\.pass)), [0])
        let stacked = Array(repeating: Item(Cells(Box(0, 0, 9, 9), in: Point(512, 512))), count: 9)
        XCTAssertEqual(Passes.plan(stacked).map(\.pass), [0, 0, 0, 0, 1, 1, 1, 1, 2])
    }

    func testTilesCoverTheBoxOnceEach() {
        let box = Box(-300, 100, 900, 700)
        for scale in [0.3, 1, 2.77] {
            let keys = TileKey.covering(box, pixels: scale)
            XCTAssertEqual(Set(keys).count, keys.count)
            let all = keys.map { $0.box(pixels: scale) }
            for key in all { XCTAssertTrue(key.meets(box)) }
            let whole = all.dropFirst().reduce(all[0]) { $0.joined($1) }
            XCTAssertTrue(whole.contains(box.min) && whole.contains(box.max))
        }
    }
}

final class MeterTests: XCTestCase {
    func testTheNumbersCoverTheLastThreeSeconds() {
        var meter = Meter()
        for i in 0..<120 { meter.frame(at: Double(i) / 60, render: 0.004) }
        XCTAssertEqual(meter.framesPerSecond, 60, accuracy: 0.01)
        meter.frame(at: 119.0 / 60 + 0.1, render: 0.004)
        XCTAssertEqual(meter.longest, 0.1, accuracy: 1e-9)
        XCTAssertEqual(meter.render, 0.004, accuracy: 1e-6)
        meter.rest()
        for i in 0..<240 { meter.frame(at: 60 + Double(i) / 60, render: 0.004) }
        XCTAssertEqual(meter.longest, 1.0 / 60, accuracy: 1e-9, "停着没画的时间不算一帧，三秒前的不再算")
    }

    func testLatencyIsFromTheSampleToTheScreen() {
        var meter = Meter()
        XCTAssertNil(meter.latency)
        for (delay, lead) in [(0.03, 0.01), (0.02, 0.02), (0.05, 0.02)] { meter.shown(at: 10, sampled: 10 - delay, lead: lead) }
        meter.shown(at: 0, sampled: 9, lead: 0) // 没显示出来的帧
        XCTAssertEqual(meter.latency!, 0.03, accuracy: 1e-9)
        XCTAssertEqual(meter.worstLatency!, 0.05, accuracy: 1e-9)
        XCTAssertEqual(meter.lead!, 0.02, accuracy: 1e-9)
    }
}
