"""Cheap execution of ordering/fail-closed logic, plus source assembly checks."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "backend/app"


class StartupInstallerContract(unittest.TestCase):
    def test_import_does_not_spawn_legacy_threads(self):
        source = (APP / "__init__.py").read_text()
        self.assertNotIn("threading.Thread(", source)
        self.assertNotIn("time.sleep(", source)
        spec = importlib.util.spec_from_file_location("startup_contract_package", APP / "__init__.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        seen = []
        module._run_installers((("first", lambda: seen.append("first")),
                                ("second", lambda: seen.append("second"))))
        self.assertEqual(seen, ["first", "second"])

        def broken():
            raise ValueError("private error detail")

        with self.assertRaisesRegex(RuntimeError, "^Startup-installatie mislukt: broken$"):
            module._run_installers((("broken", broken), ("later", lambda: seen.append("later"))))
        self.assertNotIn("later", seen)

    def test_route_assembly_and_maintenance_order(self):
        main = (APP / "main.py").read_text()
        package = (APP / "__init__.py").read_text()
        session = (APP / "session_entrypoint.py").read_text()
        final = "install_runtime_compatibility_patches(sys.modules[__name__])"
        self.assertEqual(main.count(final), 1)
        self.assertGreater(main.index(final), main.rindex("app.include_router("))
        self.assertLess(package.index('("inventory_location",'), package.index('("direct_inventory_approval",'))
        for name in ("unpacking_guard", "product_write_guard", "share_import_guard", "gmail_guard", "resend_guard"):
            self.assertIn('("' + name + '", lambda:', package)
        self.assertLess(session.index("begin_startup(maintenance_engine)"), session.index("import app.main as legacy_main"))
        self.assertLess(session.index("_inhuis_runtime_compatibility_complete"), session.index("activate_server_side_session_routes()"))
        self.assertNotIn("install_receipt_lifecycle_foundation", package)
        self.assertIn("install_receipt_lifecycle_foundation(app, legacy_main.engine)", session)
        self.assertIn('finish_startup(maintenance_engine)', session)
        self.assertIn('app.add_middleware(MaintenanceAdmissionMiddleware', session)


if __name__ == "__main__":
    unittest.main()
