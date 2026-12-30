"""One real simulator capture primitive, for readiness and checkpoint evidence."""
import os
from pathlib import Path
import subprocess
import sys
import time


def capture_screenshot(device, screenshot):
    screenshot = Path(screenshot)
    # A previous failed partial capture can never satisfy a fresh request.
    screenshot.unlink(missing_ok=True)
    try:
        subprocess.run(
            ["xcrun", "simctl", "io", device, "screenshot", str(screenshot)],
            check=True, timeout=15, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not screenshot.is_file() or screenshot.stat().st_size == 0:
            raise OSError("Empty screenshot")
    except (OSError, subprocess.SubprocessError):
        screenshot.unlink(missing_ok=True)
        raise


def verify_readiness(device, filename):
    """Check a live, rendered app before the test driver receives its fixture.

    This temporary screenshot is never checkpoint evidence.
    """
    screenshot = Path(filename)
    started = time.monotonic()
    try:
        capture_screenshot(device, screenshot)
    except (OSError, subprocess.SubprocessError) as error:
        print("INHUIS_IOS_SCREENSHOT_READINESS_FAILED " + type(error).__name__, flush=True)
        return 1
    finally:
        screenshot.unlink(missing_ok=True)
    print(f"INHUIS_IOS_SCREENSHOT_READINESS_GREEN seconds={int(time.monotonic()-started)}", flush=True)
    return 0


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_OS") != "macOS":
        raise SystemExit("CI-only simulator readiness")
    return verify_readiness(*sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
