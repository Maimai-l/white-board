import XCTest

@testable import CanvasCore

final class PagesTests: XCTestCase {
    let pages = Pages(Array(repeating: Point(600, 800), count: 40))!

    func testPagesAreStackedAndCentred() {
        let mixed = Pages([Point(600, 800), Point(300, 200), Point(600, 800)])!
        XCTAssertEqual(mixed.boxes[1], Box(150, 824, 300, 200))
        XCTAssertEqual(mixed.bounds, Box(0, 0, 600, 1848))
        XCTAssertEqual(mixed.current(Box(0, 700, 600, 400)), 1)
        XCTAssertNil(Pages([]))
    }

    func testThePageInFrontComesFirstAndPagesPassedByStaySmall() {
        let view = Box(0, 824 * 10 + 100, 600, 400)
        let still = pages.wanted(view, pixels: 4, moving: false, down: true)
        XCTAssertEqual(still.prefix(2).map(\.page), [10, 10])
        XCTAssertEqual(still[1].kind, .whole)
        XCTAssertEqual(still.filter { $0.kind == .whole }.map(\.page), [10, 11, 12, 9])
        XCTAssertEqual(pages.wanted(view, pixels: 4, moving: false, down: false).filter { $0.kind == .whole }.map(\.page), [10, 9, 8, 11])
        XCTAssertTrue(pages.wanted(view, pixels: 4, moving: true, down: true).allSatisfy { $0.kind == .small })
    }

    func testZoomedFarInOnlyTheVisiblePartIsSharp() throws {
        let view = Box(100, 200, 100, 60)
        let wanted = pages.wanted(view, pixels: 24, moving: false, down: true)
        let part = try XCTUnwrap(wanted.first { $0.kind == .part })
        XCTAssertEqual(part.pixels, 24)
        let place = pages.place(part)
        XCTAssertTrue(place.contains(view.min) && place.contains(view.max))
        XCTAssertLessThan(part.bytes, 32 << 20)
        for image in wanted { XCTAssertLessThanOrEqual(Double(image.width * image.height), 12_100_000) }
    }

    func testTheSharpPagesStayWithinTheMemoryLimit() {
        for pixels in [0.5, 2, 3.9, 4.9, 9, 20] {
            for y in stride(from: 0.0, to: 30000, by: 1777) {
                let wanted = pages.wanted(Box(0, y, 2400 / pixels, 1700 / pixels), pixels: pixels, moving: false, down: true)
                XCTAssertEqual(Set(wanted).count, wanted.count)
                XCTAssertLessThan(wanted.reduce(0) { $0 + $1.bytes }, 260 << 20)
            }
        }
    }
}
