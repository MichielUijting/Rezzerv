import XCTest

/// Exercises the real iOS accessibility/keyboard stack, not JavaScript value assignment.
/// Test data and the backend are created exclusively by the isolated macOS CI harness.
final class InhuisNativeUITests: XCTestCase {
    override func setUp() {
        super.setUp()
        continueAfterFailure = false
    }

    func testNativeKeyboardAndSessionResume() throws {
        let app = XCUIApplication(bundleIdentifier: "nl.inhuis.iosprobe")
        app.launch()
        let near = app.links["Bijna op"]
        if !near.waitForExistence(timeout: 30) {
            let more = app.buttons["Meer"]
            XCTAssertTrue(more.waitForExistence(timeout: 10), "Inhuis session/navigation missing")
            more.tap()
            let menuNear = app.buttons["Bijna op"]
            XCTAssertTrue(menuNear.waitForExistence(timeout: 10))
            menuNear.tap()
        } else {
            near.tap()
        }

        let search = app.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 20), "Real Almost-out search input missing")
        search.tap()
        let keyboard = app.keyboards.firstMatch
        XCTAssertTrue(keyboard.waitForExistence(timeout: 10), "Native iOS keyboard did not open")
        search.typeText("iOS")
        XCTAssertTrue(String(describing: search.value ?? "").contains("iOS"), "Native typed search not retained")
        XCTAssertLessThan(search.frame.maxY, keyboard.frame.minY, "Keyboard obscures the search field")

        // Tapping the top module header must close the native keyboard.
        let header = app.staticTexts["Bijna op"].firstMatch
        XCTAssertTrue(header.waitForExistence(timeout: 5))
        header.tap()
        XCTAssertFalse(keyboard.waitForExistence(timeout: 2), "Native keyboard did not close")

        // Navigate through the actual bottom action bar / More menu.
        let inventory = app.links["Voorraad"]
        if inventory.exists {
            inventory.tap()
        } else {
            let more = app.buttons["Meer"]
            XCTAssertTrue(more.waitForExistence(timeout: 10))
            more.tap()
            let menuInventory = app.buttons["Voorraad"]
            XCTAssertTrue(menuInventory.waitForExistence(timeout: 10))
            menuInventory.tap()
        }
        let article = app.links.matching(
            NSPredicate(format: "label CONTAINS %@", "P0 Historische Herberekening")
        ).firstMatch
        XCTAssertTrue(article.waitForExistence(timeout: 25), "Seeded inventory item not accessible")
        article.tap()

        let decimal = app.textFields.matching(
            NSPredicate(format: "label CONTAINS %@", "Tik om aan te passen")
        ).firstMatch
        XCTAssertTrue(decimal.waitForExistence(timeout: 20), "Exact quantity input missing")
        decimal.tap()
        XCTAssertTrue(keyboard.waitForExistence(timeout: 10), "Native numeric/decimal keyboard did not open")
        // QuantityStepper selects the existing value on focus. Require exact
        // replacement, not an appended string that happens to contain 4.0.
        let separator = Locale.current.decimalSeparator ?? "."
        let typed = "4" + separator + "0"
        decimal.typeText(typed)
        XCTAssertEqual(String(describing: decimal.value ?? "").replacingOccurrences(of: ",", with: "."), "4.0", "Native decimal input was not replaced exactly")
        XCTAssertLessThan(decimal.frame.maxY, keyboard.frame.minY, "Keyboard obscures decimal input")
        // Commit the semantically unchanged quantity, so no extra stock mutation is created.
        app.staticTexts["Actuele voorraad"].firstMatch.tap()

        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.links["Bijna op"].waitForExistence(timeout: 30) ||
            app.buttons["Meer"].waitForExistence(timeout: 10),
            "Authenticated Inhuis navigation did not survive suspend/resume")
    }
}
