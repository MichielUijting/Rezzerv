"""Cheap execution of ordering/fail-closed logic, plus source assembly checks."""
import ast
import importlib.util
from types import SimpleNamespace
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

    def test_optional_legacy_diagnosis_cleanup_on_current_route_graph(self):
        # Execute the actual nested startup function, not a copied predicate.
        package = ast.parse((APP / "__init__.py").read_text())
        cleanup = next(node for node in ast.walk(package)
                       if isinstance(node, ast.FunctionDef) and node.name == "cleanup_diagnosis")
        service = {}
        exec(compile((APP / "services/receipt_parser_diagnosis_route_cleanup.py").read_text(),
                     "diagnosis_cleanup", "exec"), service)
        source = ast.parse((APP / "api/receipt_diagnosis_routes.py").read_text())
        prefix = "/api/testing"
        paths = [prefix + decorator.args[0].value
                 for node in source.body if isinstance(node, ast.FunctionDef)
                 for decorator in node.decorator_list
                 if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                 and decorator.func.attr == "get" and isinstance(decorator.args[0], ast.Constant)]
        self.assertIn("/api/testing/receipts/parse-quality-report", paths)
        self.assertNotIn("/api/testing/receipt-parser-diagnosis", paths)
        def route(path, module_name):
            def endpoint():
                pass
            endpoint.__module__ = module_name
            return SimpleNamespace(path=path, endpoint=endpoint)
        preferred = service["_PREFERRED_DIAGNOSIS_MODULE"]
        legacy = "app.api.routes.receipt_parser_diagnosis"
        current = [route(path, preferred) for path in paths]
        app = SimpleNamespace(router=SimpleNamespace(routes=list(current)))
        service["module"] = SimpleNamespace(app=app)
        exec(compile(ast.Module(body=[cleanup], type_ignores=[]), "startup_cleanup", "exec"), service)
        service["cleanup_diagnosis"]()
        self.assertEqual(app.router.routes, current)
        old_paths = sorted(service["_DIAGNOSIS_DUPLICATE_PATHS"])
        old = route(old_paths[0], legacy)
        app.router.routes.append(old)
        service["cleanup_diagnosis"]()
        self.assertIn(old, app.router.routes)
        canonical = [route(path, preferred) for path in old_paths]
        app.router.routes.extend(canonical)
        service["cleanup_diagnosis"]()
        self.assertEqual(app.router.routes, current + canonical)


if __name__ == "__main__":
    unittest.main()
