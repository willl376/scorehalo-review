"""Tests for preserving (and displaying) artwork crops removed by masking."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from scorehalo import artwork, pipeline, serve


class ArtworkTests(unittest.TestCase):
    def test_save_crops_exact_and_hashed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "page.png"
            Image.fromarray(np.full((10, 20, 3), 255, dtype=np.uint8)).save(src)
            entries = artwork.save_crops(
                src, [{"x": 5, "y": 2, "width": 8, "height": 4, "kind": "color"}], root / "art"
            )
            self.assertEqual(len(entries), 1)
            crop = Path(entries[0]["path"])
            self.assertEqual(Image.open(crop).size, (8, 4))
            self.assertEqual(
                entries[0]["sha256"], hashlib.sha256(crop.read_bytes()).hexdigest()
            )
            self.assertEqual(entries[0]["box"]["width"], 8)

    def test_clamps_to_image(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "page.png"
            Image.fromarray(np.full((10, 20, 3), 255, dtype=np.uint8)).save(src)
            entries = artwork.save_crops(
                src, [{"x": 15, "y": 7, "width": 20, "height": 20}], root / "art"
            )
            self.assertEqual((entries[0]["width"], entries[0]["height"]), (5, 3))

    def test_no_regions_creates_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "page.png"
            Image.fromarray(np.full((10, 20, 3), 255, dtype=np.uint8)).save(src)
            self.assertEqual(artwork.save_crops(src, [], root / "art"), [])
            self.assertFalse((root / "art").exists())

    def test_pipeline_writes_crops_into_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            arr = np.full((300, 400, 3), 255, dtype=np.uint8)
            arr[180:240, 40:200] = (0, 170, 180)
            src = root / "page.png"
            Image.fromarray(arr).save(src)
            result = pipeline.run_pipeline(
                [src],
                root / "work",
                engine="stub",
                triage=False,
                mask_graphics=True,
                log=lambda *a, **k: None,
            )
            page = json.loads((Path(result.manifest)).read_text())["pages"][0]
            crops = page["restore"]["crops"]
            self.assertEqual(len(crops), 1)
            crop_path = Path(result.root) / crops[0]["path"]
            self.assertTrue(crop_path.is_file())
            self.assertEqual(
                hashlib.sha256(crop_path.read_bytes()).hexdigest(), crops[0]["sha256"]
            )
            # Detector dilates the region by its opening kernel, so the crop is
            # slightly larger than the 160x60 painted block.
            width, height = Image.open(crop_path).size
            self.assertTrue(160 <= width <= 172 and 60 <= height <= 72)

    def test_review_index_shows_crop(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "art").mkdir()
            (root / "art" / "artwork-01.png").write_bytes(b"png-bytes")
            page = {
                "index": 1,
                "source": "page.png",
                "image": None,
                "ok": True,
                "measures": 1,
                "notes": 1,
                "restore": {
                    "regions": [],
                    "crops": [
                        {
                            "path": "art/artwork-01.png",
                            "sha256": "abc",
                            "box": {"x": 1, "y": 2},
                        }
                    ],
                },
            }
            (root / "manifest.json").write_text(
                json.dumps({"engine": "stub", "pages": [page], "ok_count": 1})
            )
            html_text = serve.render_index(root, 0)
            self.assertIn("removed by masking 1", html_text)
            self.assertIn("/raw?path=art/artwork-01.png", html_text)


if __name__ == "__main__":
    unittest.main()
