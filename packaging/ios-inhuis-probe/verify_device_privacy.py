"""Audit the actual packaged iPhone app; never manufacture SDK declarations."""
import argparse
import hashlib
import json
import plistlib
from pathlib import Path

CAMERA_PURPOSE = "Inhuis gebruikt de camera om kassabonnen te fotograferen en artikelbarcodes te scannen."
# Observed in the PR 754 device archive (Capacitor Swift PM 8.6.0).
SDK_IDENTITIES = {
    "Capacitor": "com.capacitorjs.ios.Capacitor",
    "Cordova": "com.getcapacitor.ios.CapacitorCordova",
}
AUDITED_SDK_DECLARATION = {
    "NSPrivacyTracking": False,
    "NSPrivacyTrackingDomains": [],
    "NSPrivacyCollectedDataTypes": [],
    "NSPrivacyAccessedAPITypes": [],
}


def read_packaged_plist(app, relative):
    file = app / relative
    if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(app):
        raise ValueError(f"Missing or invalid packaged file: {relative}")
    data = file.read_bytes()
    try:
        value = plistlib.loads(data)
    except (ValueError, TypeError, plistlib.InvalidFileException) as exc:
        raise ValueError(f"Invalid packaged plist: {relative}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Packaged plist is not a dictionary: {relative}")
    return value, hashlib.sha256(data).hexdigest()


def audit_sdk_manifests(app):
    app = app.resolve(strict=True)
    evidence = []
    for name, identity in SDK_IDENTITIES.items():
        framework = Path("Frameworks") / f"{name}.framework"
        info, _ = read_packaged_plist(app, framework / "Info.plist")
        if info.get("CFBundleIdentifier") != identity:
            raise ValueError(f"Unexpected {name} SDK identity")
        relative = framework / "PrivacyInfo.xcprivacy"
        declaration, digest = read_packaged_plist(app, relative)
        # Exact semantic audit, not a byte pin: an SDK declaration change needs
        # review; never replace it with an empty manifest from the application.
        if (declaration != AUDITED_SDK_DECLARATION
                or declaration.get("NSPrivacyTracking") is not False):
            raise ValueError(f"{name} SDK privacy declaration changed; review required")
        evidence.append({"sdk": name, "bundle_identifier": identity,
                         "path": relative.as_posix(), "sha256": digest})
    return evidence


def verify_app(app):
    app = app.resolve(strict=True)
    sdks = audit_sdk_manifests(app)
    info, _ = read_packaged_plist(app, Path("Info.plist"))
    if info.get("NSCameraUsageDescription") != CAMERA_PURPOSE:
        raise ValueError("Missing or incorrect Inhuis camera usage description")
    return {
        "schema_version": 1,
        "bundle_identifier": info.get("CFBundleIdentifier"),
        "app_version": info.get("CFBundleShortVersionString"),
        "camera_usage_description": CAMERA_PURPOSE,
        "sdk_manifests": sdks,
        "scope": "packaged SDK declarations and camera permission only; not App Privacy or App Review approval",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera-purpose", action="store_true")
    parser.add_argument("app", type=Path, nargs="?")
    parser.add_argument("evidence", type=Path, nargs="?")
    args = parser.parse_args()
    if args.camera_purpose and args.app is None and args.evidence is None:
        print(CAMERA_PURPOSE)
        return
    if args.camera_purpose or args.app is None or args.evidence is None:
        parser.error("Provide either --camera-purpose or APP EVIDENCE")
    try:
        result = verify_app(args.app)
        args.evidence.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"iPhone archive privacy check failed: {exc}\n")
    print("INHUIS_IOS_ARCHIVE_PRIVACY_GREEN")


if __name__ == "__main__":
    main()
