"""Check notebook input patterns against local dataset layouts."""

import ast
import glob
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


GENERATOR = (
    Path(__file__).resolve().parent.parent / "kaggle" / "make_notebook.py"
)


class DatasetDiscoveryTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "_kaggle_discovery_generator", GENERATOR
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.patterns = {}
        for cell in module.CELLS:
            if cell["cell_type"] != "code":
                continue
            for node in ast.walk(ast.parse("".join(cell["source"]))):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "glob"
                    and node.func.attr == "glob"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                    and node.args[0].value.startswith("/kaggle/input/")
                ):
                    continue
                pattern = node.args[0].value
                self.assertNotIn(pattern, self.patterns)
                self.patterns[pattern] = {
                    item.arg: ast.literal_eval(item.value)
                    for item in node.keywords
                }

        self.assertEqual(len(self.patterns), 3)

    def check_layout(self, relative_folder):
        filenames = (
            "segnet_fixture.onnx",
            "scorehalo-fixture.whl",
            "page-001.png",
        )
        with TemporaryDirectory(prefix="scorehalo-discovery-") as temp:
            root = Path(temp)
            folder = root / relative_folder
            folder.mkdir(parents=True)
            for name in filenames:
                (folder / name).touch()

            for pattern, kwargs in self.patterns.items():
                with self.subTest(pattern=pattern):
                    expected = [
                        str(folder / name)
                        for name in filenames
                        if (folder / name).match(Path(pattern).name)
                    ]
                    self.assertEqual(len(expected), 1)
                    local_pattern = (
                        str(root) + pattern[len("/kaggle/input"):]
                    )
                    self.assertEqual(
                        sorted(glob.glob(local_pattern, **kwargs)),
                        sorted(expected),
                        f"Discovery failed for {relative_folder}: {pattern}",
                    )

    def test_classic_layout(self):
        self.check_layout("bundle")

    def test_nested_layout(self):
        self.check_layout("datasets/owner/bundle")


if __name__ == "__main__":
    unittest.main()
