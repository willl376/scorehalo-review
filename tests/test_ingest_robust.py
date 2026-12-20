import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scorehalo.ingest import IngestError, ingest


class IngestRobustTests(unittest.TestCase):
    def test_transparent_png_becomes_white(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "t.png"
            Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(src)
            page = ingest(src, Path(d) / "out")[0]
            with Image.open(page.image) as im:
                self.assertEqual(im.convert("RGB").getpixel((0, 0)), (255, 255, 255))

    def test_corrupt_pdf_raises_ingest_error(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "bad.pdf"
            src.write_bytes(b"not a pdf")
            with self.assertRaises(IngestError):
                ingest(src, Path(d) / "out")

    def test_corrupt_image_raises_ingest_error(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "bad.png"
            src.write_bytes(b"not an image")
            with self.assertRaises(IngestError):
                ingest(src, Path(d) / "out")


if __name__ == "__main__":
    unittest.main()
