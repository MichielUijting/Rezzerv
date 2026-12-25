"""Prove the offline wheelhouse gate rejects invalid inputs before installation."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("backend_wheels.sh").resolve()


class BackendWheelhouseContract(unittest.TestCase):
    def test_foreign_modified_missing_and_extra_wheels_fail_before_install(self):
        for fault in ("foreign", "modified", "missing", "extra"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "backend").mkdir()
                requirements = root / "backend/requirements.txt"
                requirements.write_text("invalid-placeholder==0\n")
                subprocess.run(["git", "init", "-q", str(root)], check=True)
                subprocess.run(["git", "-C", str(root), "add", "."], check=True)
                subprocess.run(["git", "-C", str(root), "-c", "user.name=CI",
                                "-c", "user.email=ci@example.invalid", "commit", "-qm", "fixture"], check=True)
                wheelhouse = root / "wheelhouse"
                wheelhouse.mkdir()
                wheel = wheelhouse / "fixture.whl"
                wheel.write_bytes(b"fixture, not an installable wheel")
                identity = "\n".join((
                    subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
                    subprocess.check_output(["uname", "-m"], text=True).strip(),
                    f"{sys.version_info.major}.{sys.version_info.minor}",
                    hashlib.sha256(requirements.read_bytes()).hexdigest() + "  backend/requirements.txt",
                )) + "\n"
                (wheelhouse / "identity.txt").write_text(identity if fault != "foreign" else "wrong head\n")
                (wheelhouse / "SHA256SUMS").write_text(
                    hashlib.sha256(wheel.read_bytes()).hexdigest() + "  ./fixture.whl\n")
                if fault == "modified":
                    wheel.write_bytes(b"other")
                elif fault == "missing":
                    wheel.unlink()
                elif fault == "extra":
                    (wheelhouse / "extra.whl").write_bytes(b"unexpected")
                env = dict(os.environ, RUNNER_TEMP=temp, GITHUB_PATH=str(root / "gha-path"))
                result = subprocess.run(["bash", str(SCRIPT), "install", str(wheelhouse)],
                                        cwd=root, env=env, capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((root / "inhuis-ios-backend-venv").exists())
                self.assertFalse((root / "gha-path").exists())


if __name__ == "__main__":
    unittest.main()
