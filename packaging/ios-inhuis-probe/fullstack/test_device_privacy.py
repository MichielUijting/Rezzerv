"""Cheap preflight tests, including negative packaged SDK/permission cases."""
import importlib.util
import plistlib
from pathlib import Path
import tempfile
import unittest

PROBE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify_device_privacy", PROBE / "verify_device_privacy.py")
privacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privacy)


class DevicePrivacyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Path(self.temp.name) / "App.app"
        self.write("Info.plist", {"CFBundleIdentifier": "nl.inhuis.app",
                                  "NSCameraUsageDescription": privacy.CAMERA_PURPOSE})
        for name, identity in privacy.SDK_IDENTITIES.items():
            self.write(f"Frameworks/{name}.framework/Info.plist", {"CFBundleIdentifier": identity})
            self.write(f"Frameworks/{name}.framework/PrivacyInfo.xcprivacy",
                       privacy.AUDITED_SDK_DECLARATION)

    def write(self, name, data):
        file = self.app / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(plistlib.dumps(data))

    def test_exact_packaged_evidence(self):
        evidence = privacy.verify_app(self.app)
        self.assertEqual(len(evidence["sdk_manifests"]), 2)
        self.assertTrue(all(len(item["sha256"]) == 64 for item in evidence["sdk_manifests"]))
        self.assertEqual(evidence["camera_usage_description"], privacy.CAMERA_PURPOSE)

    def test_app_manifest_does_not_replace_sdk_manifest(self):
        (self.app / "Frameworks/Cordova.framework/PrivacyInfo.xcprivacy").unlink()
        self.write("PrivacyInfo.xcprivacy", privacy.AUDITED_SDK_DECLARATION)
        with self.assertRaisesRegex(ValueError, "Missing or invalid"):
            privacy.verify_app(self.app)

    def test_changed_sdk_declaration_requires_review(self):
        declaration = dict(privacy.AUDITED_SDK_DECLARATION, NSPrivacyTracking=True)
        self.write("Frameworks/Capacitor.framework/PrivacyInfo.xcprivacy", declaration)
        with self.assertRaisesRegex(ValueError, "declaration changed"):
            privacy.verify_app(self.app)

    def test_sdk_identity_must_match(self):
        self.write("Frameworks/Cordova.framework/Info.plist", {"CFBundleIdentifier": "other"})
        with self.assertRaisesRegex(ValueError, "SDK identity"):
            privacy.verify_app(self.app)

    def test_camera_permission_required(self):
        for info in ({}, {"NSCameraUsageDescription": "Camera"}):
            self.write("Info.plist", info)
            with self.assertRaisesRegex(ValueError, "camera usage description"):
                privacy.verify_app(self.app)

    def test_malformed_manifest_rejected(self):
        (self.app / "Frameworks/Capacitor.framework/PrivacyInfo.xcprivacy").write_text("invalid")
        with self.assertRaisesRegex(ValueError, "Invalid packaged plist"):
            privacy.verify_app(self.app)

    def test_sdk_manifest_symlink_rejected(self):
        path = self.app / "Frameworks/Cordova.framework/PrivacyInfo.xcprivacy"
        path.unlink()
        path.symlink_to(self.app / "Frameworks/Capacitor.framework/PrivacyInfo.xcprivacy")
        with self.assertRaisesRegex(ValueError, "Missing or invalid"):
            privacy.verify_app(self.app)


if __name__ == "__main__":
    unittest.main()
