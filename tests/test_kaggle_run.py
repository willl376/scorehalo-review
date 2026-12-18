"""Test notebook recognition-run evidence without launching recognition."""
import ast
import contextlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

KAGGLE = Path(__file__).resolve().parents[1] / "kaggle"


class RunCellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        generator = runpy.run_path(
            str(KAGGLE / "make_notebook.py"),
            run_name="_run_cell_tests",
        )
        notebook = json.loads(
            (KAGGLE / "notebook.ipynb").read_text(encoding="utf-8")
        )
        cls.sources = {}
        for label, cells in (
            ("generator", generator["CELLS"]),
            ("notebook", notebook["cells"]),
        ):
            matches = [
                "".join(cell["source"])
                for cell in cells
                if cell["cell_type"] == "code"
                and "".join(cell["source"]).startswith("# --- 5.")
            ]
            if len(matches) != 1:
                raise AssertionError(f"Expected one run cell in {label}")
            cls.sources[label] = matches[0]

    def exercise(
        self, source, *, returncode=0, stale=False, launch_error=False,
        stdout="recognition stdout", stderr="recognition stderr",
    ):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            working = root / "working"
            working.mkdir()
            input_dir = root / "input"
            input_dir.mkdir()
            page = input_dir / "page-001.png"
            page.write_bytes(b"test")
            status = working / "pipeline_returncode.txt"
            wall = working / "wall_seconds.txt"
            if stale:
                status.write_text("0", encoding="utf-8")
                wall.write_text("99.99", encoding="utf-8")
                (working / "pipeline_stdout.txt").write_text(
                    "OLD STDOUT", encoding="utf-8"
                )
                (working / "pipeline_stderr.txt").write_text(
                    "OLD STDERR", encoding="utf-8"
                )

            class LocalPaths(ast.NodeTransformer):
                def visit_Constant(self, node):
                    if isinstance(node.value, str):
                        for prefix, target in (
                            ("/kaggle/working", working),
                            ("/kaggle/input", input_dir),
                        ):
                            if node.value.startswith(prefix):
                                return ast.copy_location(
                                    ast.Constant(
                                        str(target) + node.value[len(prefix):]
                                    ), node
                                )
                    return node

            tree = ast.fix_missing_locations(
                LocalPaths().visit(ast.parse(source))
            )
            command = []

            def fake_run(cmd, **kwargs):
                self.assertFalse(
                    status.exists(),
                    "Previous exit status must be removed before launch",
                )
                command.extend(cmd)
                if launch_error:
                    raise FileNotFoundError("simulated missing scorehalo CLI")
                return subprocess.CompletedProcess(
                    cmd, returncode, stdout, stderr
                )

            output = io.StringIO()
            with patch("subprocess.run", side_effect=fake_run) as runner, patch(
                "time.perf_counter", side_effect=[10.0, 12.5]
            ):
                with contextlib.redirect_stdout(output):
                    if launch_error:
                        with self.assertRaisesRegex(
                            FileNotFoundError, "simulated missing"
                        ):
                            exec(compile(tree, "<run-cell-test>", "exec"), {})
                    else:
                        exec(compile(tree, "<run-cell-test>", "exec"), {})

            runner.assert_called_once()
            self.assertEqual(
                command,
                ["scorehalo", "run", str(page), "-b", "homr",
                 "-w", str(working / "work")],
            )
            return {
                "status": status.read_text(encoding="utf-8")
                    if status.exists() else None,
                "wall": wall.read_text(encoding="utf-8")
                    if wall.exists() else None,
                "stdout_log": (
                    (working / "pipeline_stdout.txt").read_text(encoding="utf-8")
                    if (working / "pipeline_stdout.txt").exists() else None
                ),
                "stderr_log": (
                    (working / "pipeline_stderr.txt").read_text(encoding="utf-8")
                    if (working / "pipeline_stderr.txt").exists() else None
                ),
                "output": output.getvalue(),
            }

    def test_empty_input_preserves_work_and_does_not_launch(self):
        from unittest.mock import mock_open

        for label, source in self.sources.items():
            with self.subTest(source=label):
                with contextlib.ExitStack() as stack:
                    stack.enter_context(patch("glob.glob", return_value=[]))
                    remove_work = stack.enter_context(patch("shutil.rmtree"))
                    make_dirs = stack.enter_context(patch("os.makedirs"))
                    stack.enter_context(
                        patch("os.path.exists", return_value=False)
                    )
                    stack.enter_context(patch("os.remove"))
                    stack.enter_context(
                        patch("builtins.open", mock_open())
                    )
                    runner = stack.enter_context(
                        patch(
                            "subprocess.run",
                            return_value=subprocess.CompletedProcess(
                                ["scorehalo"], 0, "", ""
                            ),
                        )
                    )
                    stack.enter_context(
                        patch("time.perf_counter", side_effect=[10.0, 12.5])
                    )
                    stack.enter_context(
                        contextlib.redirect_stdout(io.StringIO())
                    )

                    with self.assertRaisesRegex(
                        ValueError, r"(?i)no.*page"
                    ):
                        exec(
                            compile(source, "<empty-input-test>", "exec"), {}
                        )

                    remove_work.assert_not_called()
                    make_dirs.assert_not_called()
                    runner.assert_not_called()

    def test_success_preserves_complete_logs(self):
        stdout = "  stdout-start\n" + "A" * 5000 + "\nstdout-end  \n"
        stderr = "  stderr-start\n" + "B" * 4000 + "\nstderr-end  \n"
        for label, source in self.sources.items():
            with self.subTest(source=label):
                result = self.exercise(source, stdout=stdout, stderr=stderr)
                self.assertEqual(result["stdout_log"], stdout)
                self.assertEqual(result["stderr_log"], stderr)

    def test_nonzero_exit_preserves_complete_logs(self):
        stdout = "  stdout-start\n" + "C" * 5000 + "\nstdout-end  \n"
        stderr = "  stderr-start\n" + "D" * 4000 + "\nstderr-end  \n"
        for label, source in self.sources.items():
            with self.subTest(source=label):
                result = self.exercise(
                    source, returncode=2, stdout=stdout, stderr=stderr
                )
                self.assertEqual(result["stdout_log"], stdout)
                self.assertEqual(result["stderr_log"], stderr)

    def test_success_writes_status_and_elapsed_time(self):
        for label, source in self.sources.items():
            with self.subTest(source=label):
                result = self.exercise(source)
                self.assertEqual(result["status"], "0")
                self.assertEqual(result["wall"], "2.50")
                self.assertIn("recognition stdout", result["output"])

    def test_nonzero_exit_records_failure_and_diagnostics(self):
        for label, source in self.sources.items():
            with self.subTest(source=label):
                result = self.exercise(source, returncode=2)
                self.assertEqual(result["status"], "2")
                self.assertEqual(result["wall"], "2.50")
                self.assertIn("recognition stderr", result["output"])
                self.assertIn("rc=2", result["output"])

    def test_previous_status_is_removed_before_launch(self):
        for label, source in self.sources.items():
            with self.subTest(source=label):
                result = self.exercise(source, stale=True, returncode=3)
                self.assertEqual(result["status"], "3")

    def test_launch_failure_does_not_leave_previous_success_status(self):
        for label, source in self.sources.items():
            with self.subTest(source=label):
                result = self.exercise(source, stale=True, launch_error=True)
                self.assertIsNone(result["status"])
                self.assertIsNone(result["wall"])
                self.assertIsNone(result["stdout_log"])
                self.assertIsNone(result["stderr_log"])


if __name__ == "__main__":
    unittest.main()
