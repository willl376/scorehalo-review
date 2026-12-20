import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scorehalo.ingest import IngestError, page_image_ppi


class PageImagePpiTests(unittest.TestCase):
    def test_reports_embedded_ppi(self):
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "scan.pdf"
            Image.new("L", (1275, 1650), 255).save(pdf, resolution=150)
            self.assertEqual(page_image_ppi(pdf), {1: 150})

    def test_non_pdf_is_rejected(self):
        with self.assertRaises(IngestError):
            page_image_ppi("page.png")


if __name__ == "__main__":
    unittest.main()
