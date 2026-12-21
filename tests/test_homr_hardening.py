import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from scorehalo.backends.base import BackendError, RecognizeRequest
from scorehalo.backends.homr_backend import HomrBackend, _failure_tail

GOOD = b"<score-partwise version='4.0'/>"


def _fake_run(payload, returncode=0):
    def fake(cmd, *, engine, **kwargs):
        Path(cmd[1]).with_suffix(".musicxml").write_bytes(payload)
        return SimpleNamespace(returncode=returncode, stdout="", stderr="")

    return fake


class HomrHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.source = self.dir / "page.png"
        self.source.write_bytes(b"png")
        self.binary = self.dir / "homr"
        self.binary.write_text("#!/bin/sh\n")
        self.binary.chmod(0o755)

    def test_failure_tail_includes_both_streams(self):
        proc = SimpleNamespace(stderr="Traceback boom", stdout="progress 50%")
        text = _failure_tail(proc)
        self.assertIn("Traceback boom", text)
        self.assertIn("progress 50%", text)

    def test_binary_rejects_nonexistent_explicit_path(self):
        with mock.patch.dict(os.environ, {"HOMR_BIN": "/no/such/homr-xyz"}):
            self.assertIsNone(HomrBackend._binary())
            self.assertFalse(HomrBackend.is_available())

    def test_binary_accepts_existing_explicit_path(self):
        with mock.patch.dict(os.environ, {"HOMR_BIN": str(self.binary)}):
            self.assertEqual(HomrBackend._binary(), str(self.binary))

    def test_undecodable_output_is_backend_error(self):
        with mock.patch.dict(os.environ, {"HOMR_BIN": str(self.binary)}), mock.patch(
            "scorehalo.backends.homr_backend.run", _fake_run(b"\xff\xfe bad")
        ):
            with self.assertRaises(BackendError) as ctx:
                HomrBackend().recognize(RecognizeRequest(self.source))
        self.assertIn("unreadable homr output", str(ctx.exception))

    def test_log_write_failure_becomes_warning(self):
        blocker = self.dir / "not-a-dir"
        blocker.write_text("x")
        request = RecognizeRequest(self.source, page=1, options={"log_dir": str(blocker)})
        with mock.patch.dict(os.environ, {"HOMR_BIN": str(self.binary)}), mock.patch(
            "scorehalo.backends.homr_backend.run", _fake_run(GOOD)
        ):
            result = HomrBackend().recognize(request)
        self.assertTrue(result.musicxml)
        self.assertTrue(any("could not save" in w for w in result.warnings))


if __name__ == "__main__":
    unittest.main()
