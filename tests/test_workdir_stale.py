import tempfile
import unittest
from pathlib import Path

from scorehalo.workdir import WorkDir


class RetireStaleTests(unittest.TestCase):
    def test_renames_old_scores_and_keeps_others(self):
        with tempfile.TemporaryDirectory() as d:
            wd = WorkDir.create(Path(d) / "w")
            (wd.root / "score.musicxml").write_text("old", encoding="utf-8")
            (wd.root / "score.mxl").write_bytes(b"old")
            (wd.root / "manifest.json").write_text("{}", encoding="utf-8")
            self.assertEqual(wd.retire_stale_outputs(), ["score.musicxml", "score.mxl"])
            self.assertFalse((wd.root / "score.musicxml").exists())
            self.assertTrue((wd.root / "score.musicxml.stale").exists())
            self.assertTrue((wd.root / "score.mxl.stale").exists())
            self.assertTrue((wd.root / "manifest.json").exists())

    def test_nothing_to_retire(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(WorkDir.create(Path(d) / "w").retire_stale_outputs(), [])


if __name__ == "__main__":
    unittest.main()
