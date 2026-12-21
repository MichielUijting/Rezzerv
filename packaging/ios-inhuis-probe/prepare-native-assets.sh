#!/usr/bin/env bash
# Ephemeral macOS generated Xcode project only; no changes to checked-in Android assets.
set -euo pipefail
[[ "${RUNNER_OS:-}" == macOS && "${GITHUB_ACTIONS:-}" == true ]]
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
app="$root/packaging/ios-inhuis-probe/ios/App/App"
source="$root/frontend/public/inhuis-app-icon.png"
icons="$app/Assets.xcassets/AppIcon.appiconset"
test -f "$source"
test -f "$icons/Contents.json"
test -f "$app/Info.plist"
filename=$(node -e 'const c=require(process.argv[1]);const i=c.images.find(x=>x.filename && x.size==="1024x1024")||c.images.find(x=>x.filename);if(!i)process.exit(1);console.log(i.filename)' "$icons/Contents.json")
[[ "$filename" != */* && "$filename" != *..* && "$filename" == *.png ]]
sips -s format png -z 1024 1024 "$source" --out "$icons/$filename" >/dev/null
sips -g pixelWidth -g pixelHeight "$icons/$filename" | grep -q 'pixelWidth: 1024'
sips -g pixelWidth -g pixelHeight "$icons/$filename" | grep -q 'pixelHeight: 1024'
/usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName Inhuis" "$app/Info.plist" ||
  /usr/libexec/PlistBuddy -c "Add :CFBundleDisplayName string Inhuis" "$app/Info.plist"
echo INHUIS_IOS_CANONICAL_ICON_AND_NAME_GREEN

# The shared receipt and barcode workflows request video, never audio.
# Use one canonical purpose string, also checked on the actual device archive.
camera_purpose=$(python3 "$root/packaging/ios-inhuis-probe/verify_device_privacy.py" --camera-purpose)
/usr/libexec/PlistBuddy -c "Set :NSCameraUsageDescription $camera_purpose" "$app/Info.plist" ||
  /usr/libexec/PlistBuddy -c "Add :NSCameraUsageDescription string $camera_purpose" "$app/Info.plist"
test "$(/usr/libexec/PlistBuddy -c 'Print :NSCameraUsageDescription' "$app/Info.plist")" = "$camera_purpose"
echo INHUIS_IOS_CAMERA_PURPOSE_GREEN

# Capacitor 8.6 creates the root controller in SceneDelegate, not the storyboard.
# Register the tightly scoped API plugin in the existing generated app.
origin=$(node "$root/packaging/ios-inhuis-probe/prepare-native-api.mjs")
if [[ -n "$origin" ]]; then
  /usr/libexec/PlistBuddy -c "Add :InhuisBackendOrigin string $origin" "$app/Info.plist"
  test "$(/usr/libexec/PlistBuddy -c 'Print :InhuisBackendOrigin' "$app/Info.plist")" = "$origin"
else
  # An unsigned compile is not a configured/testable backend connection.
  if /usr/libexec/PlistBuddy -c 'Print :InhuisBackendOrigin' "$app/Info.plist" >/dev/null 2>&1; then
    echo 'Unexpected native backend configuration' >&2
    exit 1
  fi
fi
echo INHUIS_IOS_NATIVE_API_PLUGIN_PREPARED
