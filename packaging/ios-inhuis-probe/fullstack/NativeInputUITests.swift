import XCTest

/// Exercises the real iOS accessibility/keyboard stack, not JavaScript value assignment.
/// Test data and the backend are created exclusively by the isolated macOS CI harness.
final class InhuisNativeUITests: XCTestCase {
    override func setUp() {
        super.setUp()
        continueAfterFailure = false
    }

    // Real taps and keystrokes, with explicit keyboard and field-value proof.
    private func focusKeyboard(_ field: XCUIElement, in app: XCUIApplication) {
        XCTAssertTrue(field.waitForExistence(timeout: 20), "Native input missing")
        XCTAssertTrue(field.isHittable, "Native input is not hittable")
        field.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        let keyboard = app.keyboards.firstMatch
        if !keyboard.waitForExistence(timeout: 5) {
            field.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        }
        XCTAssertTrue(keyboard.waitForExistence(timeout: 10), "Native iOS keyboard did not open")
    }

    func testNativeKeyboardAndSessionResume() throws {
        let app = XCUIApplication(bundleIdentifier: "nl.inhuis.iosprobe")
        // The isolated driver has already proved real login and opened Bijna op.
        // Attach to that live app for the keyboard and suspend/resume authority.
        // launch() unconditionally terminates a running app; on the failed run
        // that destroyed the proven screen before any native input was tested.
        // A genuinely stopped app still needs a real launch and login if needed.
        let stateBeforeAttachment = app.state
        print("INHUIS_IOS_NATIVE_STATE_BEFORE_ATTACH=\(stateBeforeAttachment.rawValue)")
        // The driver has already opened the authenticated screen. Re-activating
        // an app that is already foreground can block XCTest's launch service.
        // Leave that live screen intact; only resume or launch if needed.
        switch stateBeforeAttachment {
        case .runningForeground:
            break
        case .runningBackground, .runningBackgroundSuspended:
            app.activate()
        case .notRunning, .unknown:
            app.launch()
        @unknown default:
            XCTFail("Unexpected native app state before keyboard test")
        }
        // Prove a real native sign-in if the previous webview session is not
        // present. No injected cookies.
        let email = app.textFields.firstMatch
        let password = app.secureTextFields.firstMatch
        let search = app.searchFields.firstMatch
        let near = app.links["Bijna op"]
        let more = app.buttons["Meer"]
        // Wait for either a real login form or usable authenticated navigation.
        // A white WebView must fail as startup, not be misreported as a login.
        let ready = NSPredicate { _, _ in
            password.exists || search.exists || near.exists || more.exists
        }
        let readyExpectation = XCTNSPredicateExpectation(predicate: ready, object: app)
        XCTAssertEqual(XCTWaiter.wait(for: [readyExpectation], timeout: 40), .completed,
                       "Inhuis startup did not expose a login or authenticated navigation")
        if password.exists {
            XCTAssertTrue(email.exists, "Login email field missing")
            focusKeyboard(email, in: app)
            // WebKit can rebuild its accessibility snapshot during keyboard
            // transitions. Wait for the field to be genuinely available and
            // use short native keystroke sequences rather than a single burst.
            let exactEmail = NSPredicate { _, _ in
                (email.value as? String) == NativeFixture.email
            }
            let initialValue = (email.value as? String) ?? ""
            let placeholder = email.placeholderValue ?? ""
            if !initialValue.isEmpty && initialValue != placeholder {
                email.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue,
                                      count: initialValue.count))
            }
            let emptyEmail = NSPredicate { _, _ in
                let value = (email.value as? String) ?? ""
                return value.isEmpty || value == (email.placeholderValue ?? "")
            }
            let emptyExpectation = XCTNSPredicateExpectation(predicate: emptyEmail, object: email)
            XCTAssertEqual(XCTWaiter.wait(for: [emptyExpectation], timeout: 10), .completed,
                           "Native login email could not be cleared")
            // Confirm every typed prefix. No JavaScript injection, no cookies
            // and no acceptance of a partial or incorrect address.
            var entered = ""
            for character in NativeFixture.email {
                let key = String(character)
                email.typeText(key)
                entered.append(character)
                let prefix = entered
                let prefixPredicate = NSPredicate { _, _ in
                    (email.value as? String) == prefix
                }
                let prefixExpectation = XCTNSPredicateExpectation(predicate: prefixPredicate, object: email)
                XCTAssertEqual(XCTWaiter.wait(for: [prefixExpectation], timeout: 10), .completed,
                               "Native login email keystroke did not persist at position \(prefix.count)")
            }
            let emailExpectation = XCTNSPredicateExpectation(predicate: exactEmail, object: email)
            XCTAssertEqual(XCTWaiter.wait(for: [emailExpectation], timeout: 10), .completed,
                           "Native login email was not entered exactly")
            // The email keyboard can remain open while WebKit is still
            // transferring focus. Target the actual secure element, rather
            // than typing into whichever responder currently owns the app.
            focusKeyboard(password, in: app)
            password.typeText(NativeFixture.password)
            let populated = NSPredicate { _, _ in
                ((password.value as? String) ?? "").count >= NativeFixture.password.count
            }
            let populatedExpectation = XCTNSPredicateExpectation(predicate: populated, object: password)
            XCTAssertEqual(XCTWaiter.wait(for: [populatedExpectation], timeout: 10), .completed,
                           "Native password input was not populated")
            XCTAssertEqual(email.value as? String, NativeFixture.email,
                           "Native password entry changed the email field")
            let submit = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Inloggen")).firstMatch
            XCTAssertTrue(submit.waitForExistence(timeout: 10), "Login action missing")
            submit.tap()
        }
        // The independent setup already visits Bijna op; don't require a
        // separate navigation button if this exact screen is already visible.
        if !search.waitForExistence(timeout: 5) {
            if near.waitForExistence(timeout: 15) {
                near.tap()
            } else {
                XCTAssertTrue(more.waitForExistence(timeout: 10), "Inhuis session/navigation missing after real login")
                more.tap()
                let menuNear = app.buttons["Bijna op"]
                XCTAssertTrue(menuNear.waitForExistence(timeout: 10))
                menuNear.tap()
            }
        }
        XCTAssertTrue(search.waitForExistence(timeout: 20), "Real Almost-out search input missing")
        let keyboard = app.keyboards.firstMatch
        focusKeyboard(search, in: app)
        let initialSearch = (search.value as? String) ?? ""
        XCTAssertTrue(initialSearch.isEmpty || initialSearch == (search.placeholderValue ?? ""),
                      "Native search did not start empty")
        // A synthesized multi-key burst can return successfully without any
        // change to the focused WebKit input (observed in the exact XCResult).
        // Use the existing native per-key approach already used for login;
        // fail at the first missing key. Never inject text or accept a prefix.
        var typedSearch = ""
        for character in "iOS" {
            search.typeText(String(character))
            typedSearch.append(character)
            let prefix = typedSearch
            let prefixPredicate = NSPredicate { _, _ in (search.value as? String) == prefix }
            let prefixExpectation = XCTNSPredicateExpectation(predicate: prefixPredicate, object: search)
            let result = XCTWaiter.wait(for: [prefixExpectation], timeout: 10)
            print("INHUIS_IOS_NATIVE_SEARCH_PREFIX_LENGTH=\(prefix.count) delivered=\(result == .completed)")
            XCTAssertEqual(result, .completed, "Native search keystroke did not persist at position \(prefix.count)")
        }
        // WebKit can update the accessibility snapshot asynchronously. Require
        // the exact value of this search field after genuine native keystrokes.
        let enteredSearch = NSPredicate { _, _ in (search.value as? String) == "iOS" }
        let searchExpectation = XCTNSPredicateExpectation(predicate: enteredSearch, object: search)
        XCTAssertEqual(XCTWaiter.wait(for: [searchExpectation], timeout: 10), .completed,
                       "Native typed search not retained")
        XCTAssertLessThan(search.frame.maxY, keyboard.frame.minY, "Keyboard obscures the search field")

        // Tapping the top module header must close the native keyboard.
        let header = app.staticTexts["Bijna op"].firstMatch
        XCTAssertTrue(header.waitForExistence(timeout: 5))
        header.tap()
        let keyboardClosed = NSPredicate { _, _ in !keyboard.exists }
        let searchDismissed = XCTNSPredicateExpectation(predicate: keyboardClosed, object: keyboard)
        XCTAssertEqual(XCTWaiter.wait(for: [searchDismissed], timeout: 2), .completed,
                       "Native keyboard did not close")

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
        // The inventory row contains independent selection and quantity controls.
        // Tap its article-title area, not the center of the composite accessibility link.
        article.coordinate(withNormalizedOffset: CGVector(dx: 0.42, dy: 0.5)).tap()
        let detailHeader = app.staticTexts["Artikel in Voorraad"].firstMatch
        XCTAssertTrue(detailHeader.waitForExistence(timeout: 20), "Article detail did not open from the inventory row")

        // A visible header does not mean the backend article and stock reads
        // have completed. The failing run captured the real progress element
        // after 20s; the stock API returned successfully after 22.1s, and the
        // editable field became visible at 22.4s. Wait for that specific load
        // state to finish within the existing 45s CI proxy request deadline,
        // then require the original exact keyboard control (not a fallback).
        let loading = app.otherElements.matching(
            NSPredicate(format: "label == %@", "Artikeldetails laden")
        ).firstMatch
        if loading.exists {
            let loadStarted = ProcessInfo.processInfo.systemUptime
            let loaded = NSPredicate { _, _ in !loading.exists }
            let loadExpectation = XCTNSPredicateExpectation(predicate: loaded, object: loading)
            XCTAssertEqual(XCTWaiter.wait(for: [loadExpectation], timeout: 45), .completed,
                           "Article detail API loading did not finish")
            print("INHUIS_IOS_ARTICLE_DETAIL_LOAD_SECONDS=\(ProcessInfo.processInfo.systemUptime - loadStarted)")
        }
        let decimal = app.textFields.matching(
            NSPredicate(format: "label CONTAINS %@", "Tik om aan te passen")
        ).firstMatch
        // In the failed Intel run, article, inventory and onboarding reads all
        // exceeded the proxy's 45s deadline and returned 502. The loading
        // progress disappeared because the page entered its real error state,
        // not because the editable quantity became available. Distinguish the
        // two states and exercise the real read-only recovery button once.
        let retry = app.buttons["Opnieuw proberen"]
        let unavailable = app.staticTexts["Artikel niet beschikbaar"]
        let articleState = NSPredicate { _, _ in
            decimal.exists || (unavailable.exists && retry.exists)
        }
        let articleStateExpectation = XCTNSPredicateExpectation(predicate: articleState, object: app)
        XCTAssertEqual(XCTWaiter.wait(for: [articleStateExpectation], timeout: 20), .completed,
                       "Article detail exposed neither exact quantity nor the real error state")
        if !decimal.exists {
            XCTAssertTrue(unavailable.exists && retry.exists && retry.isHittable,
                          "Article read failed without its usable recovery action")
            print("INHUIS_IOS_NATIVE_ARTICLE_READ_RETRY")
            retry.tap()
            // No mutation or login retry. A second failed read must stay red;
            // the real input is still required before any typing or commit.
            XCTAssertTrue(decimal.waitForExistence(timeout: 55),
                          "Exact quantity input missing after one read-only recovery")
            XCTAssertFalse(unavailable.exists, "Article detail remained unavailable after recovery")
        }
        XCTAssertTrue(decimal.waitForExistence(timeout: 20), "Exact quantity input missing")
        XCTAssertTrue(decimal.isEnabled, "Exact quantity input is not enabled")
        focusKeyboard(decimal, in: app)
        XCTAssertTrue(keyboard.waitForExistence(timeout: 10), "Native numeric/decimal keyboard did not open")
        // QuantityStepper selects the existing value on focus. Require exact
        // replacement, not an appended string that happens to contain 4.0.
        let separator = Locale.current.decimalSeparator ?? "."
        let typed = NativeFixture.quantity + separator + "0"
        decimal.typeText(typed)
        XCTAssertEqual(String(describing: decimal.value ?? "").replacingOccurrences(of: ",", with: "."), NativeFixture.quantity + ".0", "Native decimal input was not replaced exactly")
        XCTAssertLessThan(decimal.frame.maxY, keyboard.frame.minY, "Keyboard obscures decimal input")
        // Commit the semantically unchanged quantity, so no extra stock mutation is created.
        detailHeader.tap()
        let decimalDismissed = XCTNSPredicateExpectation(predicate: keyboardClosed, object: keyboard)
        XCTAssertEqual(XCTWaiter.wait(for: [decimalDismissed], timeout: 5), .completed,
                       "Native decimal keyboard did not close on commit")
        let committed = NSPredicate { _, _ in
            String(describing: decimal.value ?? "").replacingOccurrences(of: ",", with: ".") == NativeFixture.quantity
        }
        let committedExpectation = XCTNSPredicateExpectation(predicate: committed, object: decimal)
        XCTAssertEqual(XCTWaiter.wait(for: [committedExpectation], timeout: 10), .completed,
                       "Semantically unchanged quantity did not commit and normalize")

        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.links["Bijna op"].waitForExistence(timeout: 30) ||
            app.buttons["Meer"].waitForExistence(timeout: 10),
            "Authenticated Inhuis navigation did not survive suspend/resume")
    }
}
