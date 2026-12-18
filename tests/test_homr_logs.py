import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from scorehalo.backends.homr_backend import HomrBackend
from scorehalo.batch import recognize_pages
from scorehalo.backends.stub import StubBackend
from scorehalo.backends.base import RecognizeRequest


class HomrLogTests(unittest.TestCase):
    def exercise(self, rc=0, output=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        src = root / "input.png"
        src.write_bytes(b"test")
        stdout = "CPU fallback on stdout\n" + "x" * 2000
        stderr = "early diagnostic\n" + "y" * 2000
        xml = StubBackend().recognize(RecognizeRequest(src)).musicxml
        def fake_run(cmd, **kwargs):
            if output:
                Path(cmd[1]).with_suffix(".musicxml").write_text(xml)
            return CompletedProcess(cmd, rc, stdout, stderr)
        opts = {"cache": True}
        with patch.object(HomrBackend, "_binary", return_value="homr"), patch(
            "scorehalo.backends.homr_backend.run", side_effect=fake_run
        ):
            outcomes = recognize_pages(HomrBackend(), [str(src)], str(root / "out"), options=opts)
        outcome = outcomes[0]
        self.assertEqual(opts, {"cache": True})
        self.assertEqual(Path(outcome.engine_logs["stdout"]).read_text(), stdout)
        self.assertEqual(Path(outcome.engine_logs["stderr"]).read_text(), stderr)
        self.assertEqual(outcome.to_dict()["engine_logs"], outcome.engine_logs)
        return outcome

    def test_full_logs_survive_success(self):
        self.assertTrue(self.exercise().ok)

    def test_full_logs_survive_nonzero_exit(self):
        self.assertIsNotNone(self.exercise(rc=1).error)

    def test_full_logs_survive_missing_xml(self):
        self.assertIsNotNone(self.exercise(output=False).error)
