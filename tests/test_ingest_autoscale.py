import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scorehalo.ingest import IngestError, ingest


class AutoScaleTests(unittest.TestCase):
    def test_scan_renders_at_half_native_ppi(self):
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "scan.pdf"
            Image.new("L", (2400, 3300), 255).save(pdf, resolution=300)
            pages = ingest(pdf, Path(d) / "out", dpi=300, auto_scale=0.5)
            self.assertEqual(pages[0].dpi, 150)
            with Image.open(pages[0].image) as img:
                self.assertEqual(img.width, 1200)

    def test_default_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "scan.pdf"
            Image.new("L", (1200, 1650), 255).save(pdf, resolution=150)
            pages = ingest(pdf, Path(d) / "out", dpi=150)
            self.assertEqual(pages[0].dpi, 150)

    def test_bad_scale_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "scan.pdf"
            Image.new("L", (100, 100), 255).save(pdf, resolution=100)
            with self.assertRaises(IngestError):
                ingest(pdf, Path(d) / "out", auto_scale=0)


if __name__ == "__main__":
    unittest.main()
