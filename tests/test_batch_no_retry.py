import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scorehalo.batch import PageOutcome, repair_odd_pages
from tests.test_batch_split_merged import _page


class NoRetryTests(unittest.TestCase):
    def test_env_skips_retries_but_keeps_note(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "pages").mkdir()
        outcomes = []
        for i in (1, 2, 3):
            vb = [1, 1, 1] if i == 2 else [1, 1, 1, 1]
            path = tmp / "pages" / f"page-{i:03d}.musicxml"
            path.write_text(_page(vb, 4), encoding="utf-8")
            outcomes.append(PageOutcome(
                index=i, source=str(path), musicxml_path=str(path), ok=True))
        logs = []
        with mock.patch.dict(os.environ, {"SCOREHALO_NO_RETRY": "1"}), \
                mock.patch("scorehalo.backends.get_backend",
                           side_effect=AssertionError("retry must not run")):
            out, notes = repair_odd_pages(
                outcomes, "homr", str(tmp), dpi=300, options={},
                raw_dir=str(tmp / "raw"), log=logs.append)
        self.assertIn("retries skipped", notes[2])
        self.assertTrue(any("retries skipped" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
