"""Publish bounded structural traceback evidence, never raw runtime logs."""
import re
import sys
from pathlib import Path

FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+),? in ([A-Za-z0-9_<>.]+)\s*$')
EXCEPTION = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Exit|Interrupt))(?::|$)")
SAFE_MESSAGES = (
    "MIGRATION_DATABASE_URL is required for PostgreSQL",
    "No module named ",
    "iOS CI: external DNS blocked",
    "iOS CI: external socket blocked",
    "Read-only file system",
    "Permission denied",
    "No such file or directory",
    "incompatible architecture",
)

def summarize(raw):
    result = []
    for line in raw.splitlines():
        # Exact markers and faulthandler frames only. Never include a raw
        # traceback line, arbitrary HTTP body, or credentials.
        if line in {
            "INHUIS_IOS_BACKEND_STARTUP_STAGE=import",
            "INHUIS_IOS_BACKEND_STARTUP_STAGE=uvicorn",
            "INHUIS_IOS_BACKEND_STARTUP_STAGE=lifespan",
            "INHUIS_IOS_BACKEND_STARTUP_STAGE=ready",
        }:
            result.append(line)
        if re.fullmatch(r"Timeout \(0:01:00\)!", line):
            result.append("startup watchdog: Python stack after 60 seconds")
        frame = FRAME.match(line)
        if frame:
            path = frame[1].replace("\\", "/")
            if "/backend/app/" in path:
                path = "backend/app/" + path.split("/backend/app/", 1)[1]
            elif "/site-packages/" in path:
                path = "site-packages/" + path.split("/site-packages/", 1)[1]
            else:
                path = path.rsplit("/", 1)[-1]
            if re.fullmatch(r"[A-Za-z0-9_./-]+", path):
                result.append(f"frame: {path}:{frame[2]} in {frame[3]}")
        exception = EXCEPTION.match(line)
        if exception:
            result.append("exception: " + exception[1])
            for marker in SAFE_MESSAGES:
                if marker in line:
                    result.append("diagnostic: " + marker.strip())
            installer = re.search(r"Startup-installatie mislukt: ([a-z_]{1,48})$", line)
            if installer and installer[1] in {
                "parser_quality", "ocr_preprocessing", "inventory_location", "unpacking_location",
                "unpacking_guard", "product_write_guard", "share_import_guard", "diagnosis_cleanup",
                "gmail_guard", "resend_guard", "direct_inventory_approval",
            }:
                result.append("startup installer: " + installer[1])
            missing = re.search(r"No module named '([A-Za-z0-9_.]+)'", line)
            if missing:
                result.append("missing module: " + missing[1])
    return "\n".join(result[-100:]) or "No Python traceback found; inspect process exit and startup phase."

if __name__ == "__main__":
    source, dest = map(Path, sys.argv[1:])
    result = summarize(source.read_text(errors="replace")) if source.exists() else "Backend log not created."
    dest.write_text(result + "\n")
    print(result)
