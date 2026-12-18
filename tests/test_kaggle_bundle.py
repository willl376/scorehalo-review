"""The Kaggle bundle is generated, so its shape is testable without a network.

These tests never call Kaggle. They check that the notebook the generator emits
is a valid notebook with the cells the run depends on, and that the two metadata
templates carry the fields `kaggle datasets create` / `kaggle kernels push`
require. A typo in either is only discovered at upload time otherwise.
"""

from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

KAGGLE_DIR = Path(__file__).resolve().parent.parent / "kaggle"


def _load(name: str):
    path = KAGGLE_DIR / name
    spec = importlib.util.spec_from_file_location(f"_kaggle_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NotebookShapeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gen = _load("make_notebook.py")

    def test_generator_emits_a_valid_notebook(self) -> None:
        cells = self.gen.CELLS
        self.assertGreaterEqual(len(cells), 6)
        for cell in cells:
            self.assertIn(cell["cell_type"], {"code", "markdown"})
            self.assertIsInstance(cell["source"], list)
        self.assertTrue(all(isinstance(line, str) for c in cells for line in c["source"]))

    def test_code_cells_compile(self) -> None:
        # A notebook cell that does not compile fails only once it is running on
        # Kaggle, which is the slowest possible place to find a syntax error.
        for index, cell in enumerate(self.gen.CELLS):
            if cell["cell_type"] != "code":
                continue
            source = "".join(cell["source"])
            with self.subTest(cell=index):
                compile(source, f"<cell {index}>", "exec")

    def test_checked_in_notebook_matches_the_generator(self) -> None:
        path = KAGGLE_DIR / "notebook.ipynb"
        self.assertTrue(path.is_file(), "run kaggle/make_notebook.py")
        nb = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)

        # Compare content, not just the cell count. A count-only check passes
        # while the checked-in notebook carries an older version of a cell --
        # which is exactly how the fallback-detection fix went missing once.
        checked_in = [(c["cell_type"], "".join(c["source"])) for c in nb["cells"]]
        generated = [(c["cell_type"], "".join(c["source"])) for c in self.gen.CELLS]
        self.assertEqual(len(checked_in), len(generated), "cell count drifted")
        for index, (got, want) in enumerate(zip(checked_in, generated)):
            with self.subTest(cell=index):
                self.assertEqual(got[0], want[0], f"cell {index} type differs")
                self.assertEqual(got[1], want[1], f"cell {index} is stale — run kaggle/make_notebook.py")

    def test_all_three_homr_fallback_messages_are_detected(self) -> None:
        # homr leaves the GPU quietly in three different places, and only one of
        # them says "CPU". Missing any one of them makes the notebook's verdict
        # a false pass, so pin all three strings.
        text = "".join(
            "".join(c["source"]) for c in self.gen.CELLS if c["cell_type"] == "code"
        ).lower()
        for marker in (
            "error while trying to load model on the gpu",  # segnet session
            "going on without gpu support",                 # decoder except branch
            "not using gpu",                                # decoder silent fallback
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_the_gpu_claim_is_actually_checked(self) -> None:
        # The whole point of the notebook: "it ran" is not "the GPU ran".
        text = "".join(
            "".join(c["source"]) for c in self.gen.CELLS if c["cell_type"] == "code"
        )
        self.assertIn("CUDAExecutionProvider", text)
        self.assertIn("not using gpu", text.lower())


class MetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load("build_bundle.py")

    def test_dataset_metadata_has_what_the_cli_needs(self) -> None:
        meta = self.mod.DATASET_METADATA
        for key in ("title", "id", "licenses", "description"):
            self.assertIn(key, meta)
        self.assertIn("/", meta["id"], "dataset id must be owner/slug")
        self.assertIsInstance(meta["licenses"], list)

    def test_kernel_metadata_has_what_the_cli_needs(self) -> None:
        meta = self.mod.KERNEL_METADATA
        for key in ("id", "title", "code_file", "language", "kernel_type", "is_private"):
            self.assertIn(key, meta)
        self.assertEqual(meta["code_file"], "notebook.ipynb")
        self.assertEqual(meta["language"], "python")
        self.assertTrue(meta["enable_gpu"], "a GPU kernel that does not ask for a GPU")
        self.assertIn(meta["dataset_sources"][0], [self.mod.DATASET_METADATA["id"]])

    def test_licence_mixture_is_stated(self) -> None:
        # homr's weights are AGPL-3.0 and are redistributed in this bundle; a
        # bundle that does not say so is a licence problem, not a typo.
        self.assertIn("AGPL", self.mod.DATASET_README)
        self.assertIn("AGPL", self.mod.DATASET_METADATA["description"])


if __name__ == "__main__":
    unittest.main()
