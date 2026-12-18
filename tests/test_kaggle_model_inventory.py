"""Exact model-inventory checks; no network or real model downloads."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / "kaggle/build_bundle.py"
SPEC = importlib.util.spec_from_file_location("_bundle_inventory", PATH)
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)


class ModelInventoryTests(unittest.TestCase):
    def populate(self, root):
        for relative in bundle.REQUIRED_MODELS:
            p = root / relative
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"test-model")

    def test_complete_inventory_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            bundle.validate_models(root)

    def test_missing_required_file_fails_before_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            missing = bundle.REQUIRED_MODELS[-1]
            (root / missing).unlink()
            with patch.object(bundle.shutil, "copy2") as copy:
                with self.assertRaises(SystemExit) as caught:
                    bundle.copy_models(root, root / "destination")
                copy.assert_not_called()
            self.assertIn(missing, str(caught.exception))

    def test_three_unrelated_fp16_files_do_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            for relative in bundle.REQUIRED_MODELS:
                if relative.endswith("_fp16.onnx"):
                    (root / relative).unlink()
            for index in range(3):
                (root / "transformer" / f"unrelated_{index}_fp16.onnx").write_bytes(b"x")
            with self.assertRaises(SystemExit):
                bundle.validate_models(root)

    def test_empty_required_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            (root / bundle.REQUIRED_MODELS[0]).write_bytes(b"")
            with self.assertRaises(SystemExit):
                bundle.validate_models(root)

    def test_title_matches_intended_slug(self):
        self.assertEqual(bundle.KERNEL_METADATA["title"], "ScoreHalo GPU smoke")
        self.assertEqual(
            bundle.KERNEL_METADATA["id"].split("/")[-1], "scorehalo-gpu-smoke"
        )


if __name__ == "__main__":
    unittest.main()
