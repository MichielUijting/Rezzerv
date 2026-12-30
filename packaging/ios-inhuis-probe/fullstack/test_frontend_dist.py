import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from frontend_dist import ARCHIVE, MANIFEST, digest, publish, restore


class SharedFrontendArtifact(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dist = self.root / "source"
        (self.dist / "assets").mkdir(parents=True)
        (self.dist / "index.html").write_text("<html></html>")
        (self.dist / "assets/app.js").write_text("x" * 101)
        self.artifact = self.root / "artifact"
        self.output = self.root / "dist"
        self.context = {"schema": 1, "head": "a" * 40, "run": "123",
                        "attempt": 1, "fingerprint": "b" * 64}

    def seal(self):
        publish(self.dist, self.artifact, self.context)

    def test_roundtrip_and_same_run_retry(self):
        self.seal()
        restore(self.artifact, self.output, dict(self.context, attempt=2))
        self.assertEqual((self.output / "index.html").read_bytes(),
                         (self.dist / "index.html").read_bytes())
        self.assertEqual((self.output / "assets/app.js").read_bytes(),
                         (self.dist / "assets/app.js").read_bytes())

    def test_wrong_head_run_toolchain_and_future_attempt(self):
        self.seal()
        for ctx in (dict(self.context, head="c" * 40),
                    dict(self.context, run="124"),
                    dict(self.context, fingerprint="c" * 64),
                    dict(self.context, attempt=0)):
            with self.subTest(ctx=ctx), self.assertRaises(ValueError):
                restore(self.artifact, self.output, ctx)
            self.assertFalse(self.output.exists())

    def test_tampered_zip_is_rejected(self):
        self.seal()
        with (self.artifact / ARCHIVE).open("ab") as stream:
            stream.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            restore(self.artifact, self.output, self.context)
        self.assertFalse(self.output.exists())

    def test_path_escape_rejected_even_with_matching_digest(self):
        self.seal()
        archive = self.artifact / ARCHIVE
        with zipfile.ZipFile(archive, "a") as out:
            out.writestr("../escaped", "no")
        manifest = self.artifact / MANIFEST
        data = json.loads(manifest.read_text())
        data["sha256"] = digest(archive)
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            restore(self.artifact, self.output, self.context)
        self.assertFalse((self.root / "escaped").exists())
        self.assertFalse(self.output.exists())

    def test_nonpublic_or_symlink_input_rejected(self):
        hidden = self.dist / ".env"
        hidden.write_text("test-only")
        with self.assertRaises(ValueError):
            self.seal()
        hidden.unlink()
        (self.dist / "symlink").symlink_to(self.dist / "index.html")
        with self.assertRaises(ValueError):
            self.seal()

    def test_missing_executable_assets_rejected(self):
        (self.dist / "assets/app.js").unlink()
        with self.assertRaisesRegex(ValueError, "missing executable assets"):
            self.seal()

    def test_refuse_to_overwrite_an_existing_dist(self):
        self.seal()
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            restore(self.artifact, self.output, self.context)
