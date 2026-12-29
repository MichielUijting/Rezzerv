"""One public frontend artifact per iOS workflow run; no mutable runtime state."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = "frontend-dist.zip"
MANIFEST = "manifest.json"
FORBIDDEN_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def fingerprint():
    # Entire tracked frontend tree, exact node/npm/platform and this recipe.
    # No external VITE_* build inputs are admitted by the isolated workflow.
    require(not any(k.startswith("VITE_") for k in os.environ),
            "unexpected frontend build environment")
    require(subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "frontend"],
                           cwd=ROOT).returncode == 0, "dirty frontend sources")
    require(not command("git", "ls-files", "--others", "--exclude-standard", "--", "frontend")
            and not any((ROOT / "frontend").glob(".env*")),
            "untracked frontend input")
    values = [command("git", "rev-parse", "HEAD:frontend"),
              command("node", "--version"), command("npm", "--version"),
              platform.system(), platform.machine(),
              os.environ.get("NODE_ENV", ""),
              hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "npm ci --no-audit --no-fund; npm run build"]
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def identity():
    run = os.environ["GITHUB_RUN_ID"]
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    require(run.isdigit() and attempt > 0, "invalid workflow identity")
    return {"schema": 1, "head": command("git", "rev-parse", "HEAD"),
            "run": run, "attempt": attempt, "fingerprint": fingerprint()}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def public_path(name):
    p = PurePosixPath(name)
    require(not p.is_absolute() and p.as_posix() == name
            and all(part not in ("", ".", "..") and not part.startswith(".")
                    for part in p.parts)
            and "\\" not in name and p.suffix.lower() not in FORBIDDEN_SUFFIXES,
            "nonpublic or invalid frontend asset path")
    return p


def files(dist):
    require(dist.is_dir() and not dist.is_symlink(), "frontend dist missing")
    result = []
    for path in sorted(dist.rglob("*")):
        require(not path.is_symlink(), "symlink in frontend dist")
        if path.is_dir():
            continue
        require(path.is_file(), "nonregular frontend asset")
        name = path.relative_to(dist).as_posix()
        public_path(name)
        result.append((name, path))
    require(any(name == "index.html" and p.stat().st_size > 0 for name, p in result)
            and any(name.startswith("assets/") and name.endswith(".js")
                    and p.stat().st_size > 100 for name, p in result),
            "frontend dist missing executable assets")
    return result


def publish(dist, artifact, ctx):
    entries = files(dist)
    artifact.mkdir(parents=True, exist_ok=False)
    archive = artifact / ARCHIVE
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as output:
        for name, path in entries:
            output.write(path, name)
    manifest = dict(ctx, sha256=digest(archive))
    (artifact / MANIFEST).write_text(json.dumps(manifest, sort_keys=True) + "\n",
                                    encoding="utf-8")


def restore(artifact, dist, ctx):
    require(not dist.exists() and not dist.is_symlink(),
            "frontend dist already exists")
    manifest = json.loads((artifact / MANIFEST).read_text(encoding="utf-8"))
    require(isinstance(manifest, dict) and set(manifest) == set(ctx) | {"sha256"},
            "invalid frontend artifact manifest")
    require(all(manifest[k] == ctx[k] for k in ctx if k != "attempt"),
            "frontend artifact belongs to another run, head or toolchain")
    require(type(manifest["attempt"]) is int and
            1 <= manifest["attempt"] <= ctx["attempt"],
            "invalid frontend artifact attempt")
    archive = artifact / ARCHIVE
    require(digest(archive) == manifest["sha256"], "frontend artifact digest mismatch")
    # Validate entries and unpack regular public files only. Do not copy any
    # directory metadata, symlinks, app data, secrets or local runtime state.
    with tempfile.TemporaryDirectory(prefix="ios-public-dist-", dir=dist.parent) as tmp:
        target = Path(tmp) / "dist"
        target.mkdir()
        seen = set()
        with zipfile.ZipFile(archive) as source:
            for info in source.infolist():
                name = public_path(info.filename)
                mode = info.external_attr >> 16
                require(not info.is_dir() and not stat.S_ISLNK(mode)
                        and name not in seen, "duplicate or invalid frontend archive entry")
                seen.add(name)
                dest = target / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with source.open(info) as inp, dest.open("xb") as out:
                    shutil.copyfileobj(inp, out)
        files(target)
        target.rename(dist)


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "fingerprint":
        print(fingerprint())
        return
    require(len(sys.argv) == 3 and sys.argv[1] in ("publish", "restore"),
            "invalid frontend artifact operation")
    artifact = Path(sys.argv[2])
    dist = ROOT / "frontend/dist"
    ctx = identity()
    if sys.argv[1] == "publish":
        publish(dist, artifact, ctx)
        print("INHUIS_IOS_SHARED_FRONTEND_PUBLISHED")
    else:
        restore(artifact, dist, ctx)
        print("INHUIS_IOS_SHARED_FRONTEND_VERIFIED")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError,
            zipfile.BadZipFile):
        # Do not log paths, environment or untrusted artifact contents.
        print("INHUIS_IOS_SHARED_FRONTEND_REJECTED", file=sys.stderr)
        raise SystemExit(1)
