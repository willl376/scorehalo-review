import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scorehalo.pipeline import run_pipeline


class StaleOutputTests(unittest.TestCase):
    def test_failed_join_retires_old_score(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "blank.png"
            Image.new("RGB", (850, 1100), "white").save(src)
            root = Path(d) / "run.work"
            root.mkdir()
            (root / "score.musicxml").write_text("<old/>", encoding="utf-8")
            result = run_pipeline([str(src)], root, engine="stub", dpi=100,
                                  log=lambda *_: None)
            self.assertIsNone(result.joined)
            self.assertFalse((root / "score.musicxml").exists())
            self.assertEqual(
                (root / "score.musicxml.stale").read_text(encoding="utf-8"), "<old/>")


if __name__ == "__main__":
    unittest.main()
