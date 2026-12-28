"""Cheap parsed source, ordering and proof-coverage contracts before Mac CI."""
import ast
import json
from pathlib import Path
import re
import unittest

from diagnostics import OPERATIONS
from plan import GROUPS, STAGE_GROUP

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "packaging/ios-inhuis-probe/fullstack"
MANIFEST = ROOT / "quality/ci/long_running_test_contracts.json"


def server_group_steps(source):
    """Evaluate the known, side-effect-free list/slice AST; never import the live server."""
    module = ast.parse(source)
    assignments = {target.id: node.value for node in module.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    full = ast.literal_eval(assignments["FULL_STEPS"])
    group_dict = assignments["GROUP_STEPS"]
    if not isinstance(group_dict, ast.Dict):
        raise AssertionError("Group map must remain statically auditable")
    result = {}
    for key_node, value in zip(group_dict.keys, group_dict.values):
        key = ast.literal_eval(key_node)
        if isinstance(value, ast.Name) and value.id == "FULL_STEPS":
            result[key] = list(full)
        elif isinstance(value, ast.Subscript) and isinstance(value.value, ast.Name) and value.value.id == "FULL_STEPS" and isinstance(value.slice, ast.Slice):
            lower = ast.literal_eval(value.slice.lower) if value.slice.lower else None
            upper = ast.literal_eval(value.slice.upper) if value.slice.upper else None
            result[key] = full[lower:upper]
        else:
            result[key] = ast.literal_eval(value)
    return result


class SourceArchitectureContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = (PROBE / "driver.js").read_text(encoding="utf-8")
        cls.server = (PROBE / "serve.py").read_text(encoding="utf-8")
        cls.groups = json.loads(MANIFEST.read_text(encoding="utf-8"))["long_running_tests"][0]["groups"]

    def test_every_stage_is_classified_and_traced(self):
        stages = set(re.findall(r"(?:if|else if)\s*\(stage === '([^']+)'\)", self.driver))
        self.assertGreaterEqual(len(stages), 30)
        self.assertEqual(stages, set(STAGE_GROUP))
        trace_names = set(re.findall(r'"([a-z][a-z0-9-]+)"', self.server.split("stages = {", 1)[1].split("}", 1)[0]))
        self.assertTrue(stages <= trace_names, sorted(stages - trace_names))

    def test_group_registry_matches_server_slices_and_every_driver_checkpoint(self):
        actual = server_group_steps(self.server)
        self.assertEqual(set(actual), {"full", *GROUPS})
        self.assertEqual(actual["full"], [s for g in GROUPS if g != "native" for s in self.groups[g]])
        for group in GROUPS:
            with self.subTest(group=group):
                self.assertEqual(actual[group], self.groups[group])
        checkpoints = set(re.findall(r"\bcheckpoint\('([^']+)'\)", self.driver))
        expected = {step for steps in self.groups.values() for step in steps}
        self.assertEqual(checkpoints, expected)

    def test_every_direct_phase_marker_has_a_safe_diagnostic_name(self):
        labels = set(re.findall(r"\bmark\('([^']+)'\)", self.driver))
        self.assertGreaterEqual(len(labels), 8)
        self.assertTrue(labels <= OPERATIONS, sorted(labels - OPERATIONS))

    def test_high_risk_ui_selectors_are_grounded_in_real_components(self):
        article = (ROOT / "frontend/src/features/articles/MobileArticlePage.jsx").read_text(encoding="utf-8")
        kassa = (ROOT / "frontend/src/features/kassa/MobileKassa.jsx").read_text(encoding="utf-8")
        for prop in ("increaseTestId", "decreaseTestId", "valueTestId"):
            expected = {"increaseTestId": "mobile-article-stock-plus",
                        "decreaseTestId": "mobile-article-stock-minus",
                        "valueTestId": "mobile-article-stock-value"}[prop]
            self.assertIn(prop + '="' + expected + '"', article)
            self.assertIn("'" + expected + "'", self.driver)
        for expected in ("mobile-kassa-list", "mobile-kassa-detail", "mobile-kassa-receipt-"):
            self.assertIn(expected, kassa)
            self.assertIn(expected, self.driver)
        self.assertIn("receipt_lines", kassa)
        self.assertIn("receipt_lines", self.driver)

    def test_almost_out_overlay_and_native_detail_navigation_contract(self):
        overlay = (ROOT / "frontend/src/features/almostOut/AlmostOutDetailOverlay.jsx").read_text(encoding="utf-8")
        mobile = (ROOT / "frontend/src/features/almostOut/MobileAlmostOut.jsx").read_text(encoding="utf-8")
        article = (ROOT / "frontend/src/features/articles/MobileArticlePage.jsx").read_text(encoding="utf-8")
        stage = self.driver.split("stage === 'almost-before'", 1)[1].split("stage ===", 1)[0]
        self.assertIn('data-testid="almost-out-detail-overlay"', overlay)
        self.assertIn('Volledige artikeldetails', overlay)
        self.assertIn('onActivate={() => setDetailRow(row)}', mobile)
        self.assertLess(stage.index("restoredLink.click()"), stage.index("element('almost-out-detail-overlay')"))
        self.assertLess(stage.index("detailAction.click()"), stage.index("element('mobile-article-detail-page')"))
        self.assertLess(stage.index("element('mobile-article-detail-page')"), stage.index("element('mobile-article-stock-value')"))
        swift = (PROBE / "NativeInputUITests.swift").read_text(encoding="utf-8")
        self.assertIn('title="Artikel in Voorraad"', article)
        self.assertIn('article.coordinate(withNormalizedOffset:', swift)
        self.assertLess(swift.index('detailHeader.waitForExistence'), swift.index('focusKeyboard(decimal'))
        self.assertIn('detailHeader.tap()', swift)
        self.assertIn('aria-label="Artikeldetails laden"', article)
        self.assertIn('NSPredicate(format: "label == %@", "Artikeldetails laden")', swift)
        self.assertIn('let loaded = NSPredicate { _, _ in !loading.exists }', swift)
        self.assertIn('XCTWaiter.wait(for: [loadExpectation], timeout: 45)', swift)
        self.assertLess(swift.index('detailHeader.waitForExistence'), swift.index('loadExpectation'))
        self.assertLess(swift.index('loadExpectation'), swift.index('decimal.waitForExistence(timeout: 20)'))
        self.assertIn('XCTAssertTrue(decimal.isEnabled', swift)
        self.assertIn('Native decimal keyboard did not close on commit', swift)
        self.assertIn('Semantically unchanged quantity did not commit and normalize', swift)

    def test_simulator_lock_is_bound_to_candidate_not_stale_literal(self):
        workflow = (PROBE.parents[2] / ".github/workflows/ios-inhuis-feasibility.yml").read_text(encoding="utf-8")
        step = workflow.split("Verify the captured dependency lock and audit", 1)[1].split("- name:", 1)[0]
        self.assertIn("git show HEAD:packaging/ios-inhuis-probe/package-lock.json", step)
        self.assertEqual(step.count("shasum -a 256 -c -"), 2)
        self.assertIn("npm audit --audit-level=high", step)
        self.assertLess(step.index("shasum -a 256 -c -"), step.index("npm ci"))
        self.assertGreater(step.rindex("shasum -a 256 -c -"), step.index("npm audit"))

    def test_native_keyboard_attaches_to_live_fixture_without_forced_termination(self):
        swift = (PROBE / "NativeInputUITests.swift").read_text(encoding="utf-8")
        driver = self.driver.split("stage === 'native-login'", 1)[1].split("stage === 'almost-login'", 1)[0]
        self.assertIn("await authenticated(fixture.almost_out.email)", driver)
        self.assertIn("await element('mobile-almost-out-page')", driver)
        self.assertIn("await checkpoint('00-native-ready')", driver)
        self.assertIn("let stateBeforeAttachment = app.state", swift)
        self.assertIn("switch stateBeforeAttachment {", swift)
        self.assertIn("case .runningForeground:\n            break", swift)
        self.assertIn("case .runningBackground, .runningBackgroundSuspended:\n            app.activate()", swift)
        self.assertIn("case .notRunning, .unknown:\n            app.launch()", swift)
        self.assertIn("INHUIS_IOS_NATIVE_STATE_BEFORE_ATTACH=", swift)
        self.assertLess(swift.index("case .runningForeground:"), swift.index("app.activate()"))
        self.assertEqual(swift.count("app.launch()"), 1)
        self.assertIn("password.exists || search.exists || near.exists || more.exists", swift)
        self.assertIn("Inhuis startup did not expose a login or authenticated navigation", swift)
        self.assertLess(swift.index("XCTWaiter.wait(for: [readyExpectation]"), swift.index("if password.exists"))
        self.assertIn("XCUIDevice.shared.press(.home)\n        app.activate()", swift)
        self.assertIn("Authenticated Inhuis navigation did not survive suspend/resume", swift)

    def test_native_password_targets_secure_field_and_preserves_login_proof(self):
        swift = (PROBE / "NativeInputUITests.swift").read_text(encoding="utf-8")
        self.assertIn("for character in NativeFixture.email", swift)
        self.assertIn("email.typeText(key)", swift)
        self.assertIn("XCTWaiter.wait(for: [prefixExpectation]", swift)
        self.assertIn("(email.value as? String) == prefix", swift)
        self.assertIn("(email.value as? String) == NativeFixture.email", swift)
        self.assertNotIn("app.typeText(NativeFixture.email)", swift)
        self.assertIn("XCTWaiter.wait(for: [emailExpectation]", swift)
        self.assertIn("password.typeText(NativeFixture.password)", swift)
        self.assertNotIn("app.typeText(NativeFixture.password)", swift)
        self.assertIn("Native password input was not populated", swift)
        self.assertIn("Native password entry changed the email field", swift)
        self.assertIn("XCTWaiter.wait(for: [populatedExpectation]", swift)
        self.assertLess(swift.index("password.typeText(NativeFixture.password)"),
                        swift.index("submit.tap()"))
        self.assertIn("Authenticated Inhuis navigation did not survive suspend/resume", swift)

    def test_native_keyboard_dismissal_waits_for_absence_not_presence(self):
        swift = (PROBE / "NativeInputUITests.swift").read_text(encoding="utf-8")
        # A visible keyboard must not satisfy the post-tap wait. Retain the
        # original two deadlines, the real taps and the decimal normalization.
        self.assertIn("let dismissed = NSPredicate { _, _ in !app.keyboards.firstMatch.exists }", swift)
        self.assertIn("XCTNSPredicateExpectation(predicate: dismissed, object: app)", swift)
        self.assertIn("XCTAssertEqual(XCTWaiter.wait(for: [dismissalExpectation], timeout: timeout), .completed, message)", swift)
        self.assertNotIn("XCTAssertFalse(keyboard.waitForExistence", swift)
        search_dismissal = 'assertKeyboardDismissed(in: app, timeout: 2, message: "Native keyboard did not close")'
        decimal_dismissal = 'assertKeyboardDismissed(in: app, timeout: 5, message: "Native decimal keyboard did not close on commit")'
        self.assertLess(swift.index("header.tap()"), swift.index(search_dismissal))
        self.assertLess(swift.index("detailHeader.tap()"), swift.index(decimal_dismissal))
        self.assertLess(swift.index(decimal_dismissal), swift.index("let committed = NSPredicate"))
        self.assertIn("Semantically unchanged quantity did not commit and normalize", swift)

    def test_more_navigation_proves_settings_session_and_central_back_control(self):
        stage = self.driver.split("stage === 'more'", 1)[1].split("stage ===", 1)[0]
        chrome = (ROOT / "frontend/src/app/MobileAppChrome.jsx").read_text(encoding="utf-8")
        router = (ROOT / "frontend/src/app/router/AppRouter.jsx").read_text(encoding="utf-8")
        settings = (ROOT / "frontend/src/features/settings/SettingsPage.jsx").read_text(encoding="utf-8")
        routes = (ROOT / "frontend/src/features/home/recentActionUsage.js").read_text(encoding="utf-8")
        self.assertIn('data-testid={`mobile-more-dialog-${tile.key}`}', chrome)
        self.assertIn("instellingen: '/instellingen'", routes)
        self.assertIn("path: '/instellingen', element: <ProtectedSettingsRoute><SettingsPage />", router)
        self.assertIn('data-testid="settings-page"', settings)
        self.assertIn('backTestId="mobile-global-back"', chrome)
        self.assertIn("dialog?.querySelector('[data-testid=\"mobile-more-dialog-instellingen\"]')", stage)
        self.assertIn("visible(dialog) && visible(node) && !node.disabled", stage)
        self.assertNotIn("location.pathname !== startPath", stage)
        self.assertEqual(stage.count("await click('mobile-global-bottom-nav-meer')"), 2)
        ordered = ("checkpoint('11-meer')", "close.click()", "destination.click()",
                   "location.pathname === '/instellingen'", "authenticated(fixture.email)",
                   "element('settings-page')", "openedHeader?.querySelector('[data-testid=\"mobile-global-back\"]')",
                   "getComputedStyle(openedHeader).position", "back.click()",
                   "location.pathname === '/home'", "element('mobile-home-page')", "move('settings-reopen'")
        positions = [stage.rindex(token) if token == "element('mobile-home-page')" or token == "location.pathname === '/home'" else stage.index(token)
                     for token in ordered]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("openedHeader.querySelector('h1')?.textContent.trim() === 'Instellingen'", stage)
        self.assertIn("back.getBoundingClientRect().bottom > window.innerHeight", stage)
        self.assertTrue({"mobile-more-dialog", "Meer navigates into a real module",
                         "settings-page", "module header and back button"} <= OPERATIONS)

    def test_registration_and_unpacking_preserve_native_assertions(self):
        register = self.driver.split("stage === 'register'", 1)[1].split("stage ===", 1)[0]
        self.assertIn("parseFloat(style.paddingTop) > 0 && parseFloat(style.paddingBottom) > 0", register)
        self.assertLess(register.index("return ready"), register.index("checkpoint('02-registration')"))
        self.assertIn("if (!(top > 0 && bottom > 0)) throw Error", self.driver)
        unpack = self.driver.split("stage === 'unpacking'", 1)[1].split("stage ===", 1)[0]
        self.assertIn("textContent.includes('Direct')", unpack)
        self.assertIn("?.checked", unpack)
        self.assertIn("Niet alle geselecteerde regels zijn compleet", unpack)
        self.assertIn("Verwerking afgerond|Geselecteerde artikelen verwerkt", unpack)
        self.assertIn("!visible(id('receipt-line-'+line))", unpack)
        self.assertLess(unpack.index("ok.click()"), unpack.index("checkpoint('15-uitpakken-verwerkt')"))

    def test_linux_fixture_boundary_and_public_receipt_contract(self):
        def load_function(path, name):
            node = next(n for n in ast.parse(path.read_text()).body
                        if isinstance(n, ast.FunctionDef) and n.name == name)
            namespace = {}
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
            return namespace[name]
        allowed = load_function(PROBE / "inventory_pages_fixture.py", "isolated_environment")
        env = {"GITHUB_ACTIONS":"true", "RUNNER_OS":"Linux", "IOS_CI_STARTUP_ONLY":"true",
               "REZZERV_ENV":"test", "POSTGRES_DB":"inhuis_ios_ci",
               "DATABASE_URL":"postgresql://rezzerv_app@127.0.0.1:15432/inhuis_ios_ci"}
        self.assertTrue(allowed(env))
        for key in ("GITHUB_ACTIONS", "IOS_CI_STARTUP_ONLY", "REZZERV_ENV", "POSTGRES_DB", "DATABASE_URL"):
            self.assertFalse(allowed(dict(env, **{key:"invalid"})), key)
        self.assertTrue(allowed(dict(env, RUNNER_OS="macOS", IOS_CI_STARTUP_ONLY="")))
        approved = load_function(PROBE / "linux_api_contract.py", "approved_receipt")
        self.assertTrue(approved({"approved_at":"2026-01-01", "po_norm_status":"controlled"}))
        self.assertFalse(approved({"approved_at":None, "parse_status":"approved"}))
        status = (ROOT / "backend/app/services/receipt_ssot_status.py").read_text()
        self.assertIn('payload.pop("parse_status", None)', status)
        self.assertNotIn(".parse_status ===", self.driver)
        self.assertIn("verify()", (PROBE / "linux_api_contract.py").read_text())
        self.assertIn("p0_kassa_review_fixture.py verify", (PROBE / "run.sh").read_text())


if __name__ == "__main__":
    unittest.main()
