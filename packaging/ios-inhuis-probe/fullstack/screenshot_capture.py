"""Bounded real simulator capture for the isolated iOS CI harness."""
import argparse
import json
from pathlib import Path
import subprocess
import time

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CAPTURE_TIMEOUT = 15


def capture(device, destination, evidence, checkpoint):
    """Emit only a fixed outcome, elapsed time and return code; no raw stderr."""
    destination = Path(destination)
    started = time.monotonic()
    code = None
    outcome = "ok"
    try:
        # Never accept a stale or partial previous image.
        destination.unlink(missing_ok=True)
        subprocess.run(["xcrun", "simctl", "io", device, "screenshot", str(destination)],
                       check=True, timeout=CAPTURE_TIMEOUT,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with destination.open("rb") as stream:
            if stream.read(8) != PNG_SIGNATURE or destination.stat().st_size <= 8:
                outcome = "invalid_image"
    except subprocess.TimeoutExpired:
        outcome = "timeout"
    except subprocess.CalledProcessError as error:
        outcome, code = "command_failed", error.returncode
    except OSError:
        outcome = "filesystem_or_launch_error"
    if outcome != "ok":
        destination.unlink(missing_ok=True)
    event = {"checkpoint": checkpoint, "outcome": outcome,
             "elapsed_ms": round((time.monotonic() - started) * 1000),
             "exit_code": code}
    with Path(evidence).open("a", encoding="utf-8") as output:
        output.write(json.dumps(event) + "\n")
    print("INHUIS_IOS_SCREENSHOT_CAPTURE " + json.dumps(event), flush=True)
    return outcome == "ok"


def preflight(device, temporary, evidence):
    """Exercise exact capture path before the driver can submit any action."""
    temporary = Path(temporary)
    for attempt in range(1, 4):
        try:
            if capture(device, temporary, evidence, "preflight"):
                return True
        finally:
            temporary.unlink(missing_ok=True)
        if attempt < 3:
            time.sleep(attempt)
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("device")
    parser.add_argument("temporary")
    parser.add_argument("evidence")
    args = parser.parse_args()
    raise SystemExit(0 if preflight(args.device, args.temporary, args.evidence) else 1)
