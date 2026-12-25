"""Cheap execution of ordering/fail-closed logic, plus source assembly checks."""
import ast
import builtins
import importlib.util
from types import SimpleNamespace, ModuleType
import os
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch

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


class ReceiptImageStartupContract(unittest.TestCase):
    def setUp(self):
        # Exercise the actual production module without installing ML/image
        # binaries on the cheap source-contract runner.
        self.imports = []
        self.unavailable = False
        image = Mock(width=96, height=160)
        image.convert.return_value = image
        image.save.side_effect = lambda buffer, **kwargs: buffer.write(b"png")
        self.image = image
        pil = ModuleType("PIL")
        pil.Image = SimpleNamespace(open=Mock(return_value=image), new=Mock(return_value=image))
        pil.ImageOps = SimpleNamespace(exif_transpose=lambda value: value)
        rembg = ModuleType("rembg")
        self.remove = rembg.remove = Mock(return_value=b"rgba")
        original_import = builtins.__import__

        def observe_import(name, *args, **kwargs):
            if name == "rembg":
                self.imports.append(name)
                if self.unavailable:
                    raise ImportError("test dependency unavailable")
            return original_import(name, *args, **kwargs)

        spec = importlib.util.spec_from_file_location(
            "receipt_image_startup_contract",
            APP / "receipt_ingestion/preprocessing/receipt_image_preprocessing.py",
        )
        self.module = importlib.util.module_from_spec(spec)
        patches = (
            patch.dict(sys.modules, {"PIL": pil, "numpy": None, "cv2": None,
                                     "rembg": rembg, spec.name: self.module}),
            patch("builtins.__import__", side_effect=observe_import),
            patch.dict(os.environ, {"REZZERV_RECEIPT_STARTUP_REMBG_WARMUP": "false",
                                    "REZZERV_RECEIPT_PREPROCESS_DEBUG_DIR": ""}),
        )
        for controller in patches:
            controller.start()
            self.addCleanup(controller.stop)
        spec.loader.exec_module(self.module)

    def test_import_disabled_warmup_and_nonimage_do_not_load_rembg(self):
        self.assertEqual(self.imports, [])
        self.assertEqual(self.module.warm_receipt_image_preprocessing()["status"], "skipped")
        payload, decision = self.module.apply_receipt_image_preprocessing(b"pdf", "receipt.pdf")
        self.assertEqual(payload, b"pdf")
        self.assertEqual(decision.fallback_reason, ["unsupported_image_suffix"])
        self.assertEqual(self.imports, [])
        self.remove.assert_not_called()

    def test_enabled_warmup_and_real_image_share_one_loader(self):
        with patch.dict(os.environ, {"REZZERV_RECEIPT_STARTUP_REMBG_WARMUP": "true"}):
            self.assertEqual(self.module.warm_receipt_image_preprocessing()["status"], "ok")
        with patch.object(self.module, "_perspective_normalize_from_dark_receipt_region",
                          return_value=(self.image, {"applied": True}, None)):
            output, decision = self.module.apply_receipt_image_preprocessing(b"photo", "receipt.jpg")
        self.assertEqual(output, b"png")
        self.assertEqual(decision.selected_route, "R9-33F_rembg_dark_region_perspective_normalized")
        self.assertEqual(self.imports, ["rembg"])
        self.assertEqual(self.remove.call_args_list, [call(b"png"), call(b"photo")])

    def test_first_photo_loads_dependency_and_missing_import_keeps_safe_fallback(self):
        self.unavailable = True
        output, decision = self.module.apply_receipt_image_preprocessing(b"photo", "receipt.jpg")
        self.assertEqual(output, b"png")
        self.assertEqual(decision.selected_route, "original_safe_fallback")
        self.assertEqual(decision.fallback_reason, ["rembg_unavailable"])
        with patch.dict(os.environ, {"REZZERV_RECEIPT_STARTUP_REMBG_WARMUP": "true"}):
            self.assertEqual(self.module.warm_receipt_image_preprocessing()["status"], "rembg_unavailable")
        self.assertEqual(self.imports, ["rembg"])
        self.remove.assert_not_called()

    def test_first_photo_uses_existing_safe_fallback_when_remove_fails(self):
        self.remove.side_effect = RuntimeError("model error")
        output, decision = self.module.apply_receipt_image_preprocessing(b"photo", "receipt.jpg")
        self.assertEqual(output, b"png")
        self.assertEqual(decision.selected_route, "original_safe_fallback")
        self.assertEqual(decision.fallback_reason, ["rembg_failed:RuntimeError"])
        self.assertEqual(self.imports, ["rembg"])
        self.remove.assert_called_once_with(b"photo")



if __name__ == "__main__":
    unittest.main()
