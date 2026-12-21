import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from scorehalo.backends.base import BackendError, RecognizeRequest
from scorehalo.backends.oemer_backend import OemerBackend, _failure_tail


def _fake_run(payload):
    def fake(cmd, *, engine, **kwargs):
        Path(cmd[1]).with_suffix(".musicxml").write_bytes(payload)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    return fake


class OemerHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.source = self.dir / "page.png"
        self.source.write_bytes(b"png")
        self.binary = self.dir / "oemer"
        self.binary.write_text("#!/bin/sh\n")
        self.binary.chmod(0o755)

    def test_failure_tail_includes_both_streams(self):
        proc = SimpleNamespace(stderr="progress 10%", stdout="Error: no staff found")
        text = _failure_tail(proc)
        self.assertIn("progress 10%", text)
        self.assertIn("Error: no staff found", text)

    def test_binary_rejects_nonexistent_explicit_path(self):
        with mock.patch.dict(os.environ, {"OEMER_BIN": "/no/such/oemer-xyz"}):
            self.assertIsNone(OemerBackend._binary())
            self.assertFalse(OemerBackend.is_available())

    def test_binary_accepts_existing_explicit_path(self):
        with mock.patch.dict(os.environ, {"OEMER_BIN": str(self.binary)}):
            self.assertEqual(OemerBackend._binary(), str(self.binary))

    def test_failed_run_reports_both_streams(self):
        def failing(cmd, *, engine, **kwargs):
            return SimpleNamespace(returncode=1, stdout="Error: no staff found", stderr="noise")

        with mock.patch.dict(os.environ, {"OEMER_BIN": str(self.binary)}), mock.patch(
            "scorehalo.backends.oemer_backend.run", failing
        ):
            with self.assertRaises(BackendError) as ctx:
                OemerBackend().recognize(RecognizeRequest(self.source))
        self.assertIn("no staff found", str(ctx.exception))

    def test_undecodable_output_is_backend_error(self):
        with mock.patch.dict(os.environ, {"OEMER_BIN": str(self.binary)}), mock.patch(
            "scorehalo.backends.oemer_backend.run", _fake_run(b"\xff\xfe bad")
        ):
            with self.assertRaises(BackendError) as ctx:
                OemerBackend().recognize(RecognizeRequest(self.source))
        self.assertIn("unreadable oemer output", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
