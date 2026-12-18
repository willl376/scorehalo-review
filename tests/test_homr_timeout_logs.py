"""Preserve partial homr logs when the subprocess times out."""

import tempfile
import unittest
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import patch

from scorehalo.backends.homr_backend import HomrBackend
from scorehalo.batch import recognize_pages


class HomrTimeoutLogTests(unittest.TestCase):
    def exercise(self, stdout, stderr, expected_stdout, expected_stderr):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input.png"
            source.write_bytes(b"test")
            work = root / "out"
            expired = TimeoutExpired(
                cmd=["homr", "input.png"],
                timeout=1,
                output=stdout,
                stderr=stderr,
            )
            with patch.object(HomrBackend, "_binary", return_value="homr"), patch(
                "scorehalo.backends._exec.subprocess.run",
                side_effect=expired,
            ):
                outcomes = recognize_pages(
                    HomrBackend(), [str(source)], str(work)
                )

            self.assertEqual(len(outcomes), 1)
            outcome = outcomes[0]
            self.assertFalse(outcome.ok)
            self.assertIn("exceeded its", outcome.error)
            self.assertIn("SCOREHALO_HOMR_TIMEOUT", outcome.error)
            self.assertEqual(set(outcome.engine_logs), {"stdout", "stderr"})
            self.assertEqual(
                Path(outcome.engine_logs["stdout"]).read_text(encoding="utf-8"),
                expected_stdout,
            )
            self.assertEqual(
                Path(outcome.engine_logs["stderr"]).read_text(encoding="utf-8"),
                expected_stderr,
            )
            self.assertIsNone(outcome.musicxml_path)

    def test_timeout_preserves_bytes_and_replaces_invalid_utf8(self):
        self.exercise(
            b"Going on without GPU support\n",
            b"partial diagnostic: \xff",
            "Going on without GPU support\n",
            "partial diagnostic: \ufffd",
        )

    def test_timeout_preserves_text(self):
        self.exercise(
            "partial stdout\n", "partial stderr\n",
            "partial stdout\n", "partial stderr\n",
        )

    def test_timeout_without_output_saves_empty_logs(self):
        self.exercise(None, None, "", "")


if __name__ == "__main__":
    unittest.main()
