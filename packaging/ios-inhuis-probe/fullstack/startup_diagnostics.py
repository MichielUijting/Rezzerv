"""Publish bounded structural traceback evidence, never raw runtime logs."""
import re
import sys
from pathlib import Path

FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+), in ([A-Za-z0-9_<>.]+)\s*$')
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
            missing = re.search(r"No module named '([A-Za-z0-9_.]+)'", line)
            if missing:
                result.append("missing module: " + missing[1])
    return "\n".join(result[-100:]) or "No Python traceback found; inspect process exit and startup phase."

if __name__ == "__main__":
    source, dest = map(Path, sys.argv[1:])
    result = summarize(source.read_text(errors="replace")) if source.exists() else "Backend log not created."
    dest.write_text(result + "\n")
    print(result)
