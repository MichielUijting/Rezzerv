"""Reject absent and corrupted native runtime assets before mounting or execution."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("postgres_runtime.sh").resolve()


class PinnedPostgresRuntimeContract(unittest.TestCase):
    def test_missing_and_modified_runtime_never_mount_or_publish_path(self):
        for fault in ("missing", "corrupt"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                artifact = root / "inhuis-ios-postgresql-17"
                artifact.mkdir()
                if fault == "corrupt":
                    (artifact / "Postgres-2.9.7-17.dmg").write_bytes(b"not the release")
                fake = root / "fake"
                fake.mkdir()
                mount = fake / "hdiutil"
                mount.write_text("#!/usr/bin/env bash\ntouch \"$RUNNER_TEMP/mount-attempted\"\nexit 1\n")
                mount.chmod(0o755)
                env = dict(os.environ, GITHUB_ACTIONS="true", RUNNER_OS="macOS",
                           RUNNER_TEMP=temp, GITHUB_PATH=str(root / "gha-path"),
                           GITHUB_ENV=str(root / "gha-env"), PATH=str(fake) + os.pathsep + os.environ["PATH"])
                result = subprocess.run(["bash", str(SCRIPT), "install"], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((root / "mount-attempted").exists())
                self.assertFalse((root / "gha-path").exists())
                self.assertFalse((root / "gha-env").exists())


if __name__ == "__main__":
    unittest.main()
