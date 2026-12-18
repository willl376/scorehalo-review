"""Exercise the runtime model-validation block with temporary files."""
import contextlib
import io
import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

KAGGLE = Path(__file__).resolve().parents[1] / "kaggle"


class RuntimeModelTests(unittest.TestCase):
    def test_runtime_inventory_validation(self):
        generated = runpy.run_path(str(KAGGLE / "make_notebook.py"))["CELLS"]
        saved = json.loads((KAGGLE / "notebook.ipynb").read_text())["cells"]
        for label, cells in (("generator", generated), ("notebook", saved)):
            matches = [
                "".join(c["source"]) for c in cells
                if c["cell_type"] == "code"
                and "".join(c["source"]).startswith("# --- 3.")
            ]
            self.assertEqual(len(matches), 1)
            block = matches[0].split("paths = default_config.filepaths", 1)
            self.assertEqual(len(block), 2)
            code = "paths = default_config.filepaths" + block[1]
            for variant in ("396", "465"):
                for fault in (None, "missing", "empty", "wrong_fp16", "missing_fp32"):
                    with self.subTest(source=label, variant=variant, fault=fault):
                        with tempfile.TemporaryDirectory() as tmp:
                            root = Path(tmp)
                            names = [
                                "segnet.onnx", "segnet_fp16.onnx",
                                f"encoder_{variant}.onnx",
                                f"encoder_{variant}_fp16.onnx",
                                f"decoder_{variant}.onnx",
                                f"decoder_{variant}_fp16.onnx",
                            ]
                            files = [root / name for name in names]
                            for f in files:
                                f.write_bytes(b"model")
                            if fault == "missing":
                                files[5].unlink()
                            elif fault == "empty":
                                files[3].write_bytes(b"")
                            elif fault == "missing_fp32":
                                files[2].unlink()
                            elif fault == "wrong_fp16":
                                for f in files[1::2]:
                                    f.unlink()
                                for i in range(3):
                                    (root / f"unrelated_{i}_fp16.onnx").write_bytes(b"x")
                            paths = SimpleNamespace(**dict(zip(
                                ("encoder_path", "encoder_path_fp16",
                                 "decoder_path", "decoder_path_fp16"),
                                map(str, files[2:]),
                            )))
                            ns = {
                                "os": os,
                                "segnet_path_onnx": str(files[0]),
                                "segnet_path_onnx_fp16": str(files[1]),
                                "default_config": SimpleNamespace(filepaths=paths),
                            }
                            with contextlib.redirect_stdout(io.StringIO()):
                                if fault:
                                    with self.assertRaisesRegex(
                                        RuntimeError, "Missing or empty required homr models"
                                    ):
                                        exec(code, ns)
                                else:
                                    exec(code, ns)
                                    self.assertEqual(len(ns["required_models"]), 6)
                                    self.assertEqual(ns["missing_models"], [])
