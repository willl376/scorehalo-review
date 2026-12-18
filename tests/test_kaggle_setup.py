"""Exercise notebook setup cells without installs, network, or GPU."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

KAGGLE = Path(__file__).resolve().parents[1] / "kaggle"


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "_setup_generator", KAGGLE / "make_notebook.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        notebook = json.loads(
            (KAGGLE / "notebook.ipynb").read_text(encoding="utf-8"))
        cls.cells = {}
        for label, cells in (
            ("generator", gen.CELLS), ("notebook", notebook["cells"])
        ):
            cls.cells[label] = {}
            for section in (2, 4):
                matches = [
                    "".join(c["source"]) for c in cells
                    if c["cell_type"] == "code"
                    and "".join(c["source"]).startswith(f"# --- {section}.")
                ]
                if len(matches) != 1:
                    raise AssertionError(
                        f"Expected one section {section} in {label}")
                cls.cells[label][section] = matches[0]

    def test_dependency_command_failures_stop_cell(self):
        for label, cells in self.cells.items():
            for failed_call in (1, 2, 3):
                with self.subTest(source=label, failed_call=failed_call):
                    calls = []
                    def fake_run(cmd, **kwargs):
                        calls.append(cmd)
                        rc = 1 if len(calls) == failed_call else 0
                        return subprocess.CompletedProcess(
                            cmd, rc, "command output", "diagnostic")
                    output = io.StringIO()
                    with patch("subprocess.run", side_effect=fake_run):
                        with contextlib.redirect_stdout(output):
                            with self.assertRaises(subprocess.CalledProcessError):
                                exec(cells[2], {})
                    self.assertEqual(len(calls), failed_call)
                    self.assertIn("diagnostic", output.getvalue())

    def test_failed_provider_probe_stops_cell(self):
        for label, cells in self.cells.items():
            with self.subTest(source=label):
                calls = []
                def fake_run(cmd, **kwargs):
                    calls.append(cmd)
                    rc = 1 if len(calls) == 4 else 0
                    return subprocess.CompletedProcess(cmd, rc, "", "probe error")
                with patch("subprocess.run", side_effect=fake_run):
                    with contextlib.redirect_stdout(io.StringIO()):
                        with self.assertRaises(subprocess.CalledProcessError):
                            exec(cells[2], {})
                self.assertEqual(len(calls), 4)

    def test_successful_cpu_only_probe_remains_nonfatal(self):
        for label, cells in self.cells.items():
            with self.subTest(source=label):
                def fake_run(cmd, **kwargs):
                    return subprocess.CompletedProcess(
                        cmd, 0, "CPUExecutionProvider", "")
                namespace = {}
                with patch("subprocess.run", side_effect=fake_run):
                    with contextlib.redirect_stdout(io.StringIO()):
                        exec(cells[2], namespace)
                self.assertIs(namespace["CUDA_OK"], False)

    def test_cuda_probe_success(self):
        for label, cells in self.cells.items():
            with self.subTest(source=label):
                def fake_run(cmd, **kwargs):
                    return subprocess.CompletedProcess(
                        cmd, 0, "CUDAExecutionProvider", "")
                namespace = {}
                with patch("subprocess.run", side_effect=fake_run):
                    with contextlib.redirect_stdout(io.StringIO()):
                        exec(cells[2], namespace)
                self.assertIs(namespace["CUDA_OK"], True)

    def test_missing_or_ambiguous_wheels_stop_before_pip(self):
        for label, cells in self.cells.items():
            for wheels in ([], ["first.whl", "second.whl"]):
                with self.subTest(source=label, wheels=wheels):
                    with patch("glob.glob", return_value=wheels), patch(
                        "subprocess.run"
                    ) as runner:
                        with contextlib.redirect_stdout(io.StringIO()):
                            with self.assertRaisesRegex(
                                RuntimeError, "Expected exactly one"):
                                exec(cells[4], {})
                    runner.assert_not_called()

    def test_wheel_install_failure_stops_before_doctor(self):
        for label, cells in self.cells.items():
            with self.subTest(source=label):
                def fake_run(cmd, **kwargs):
                    return subprocess.CompletedProcess(
                        cmd, 1, "", "wheel installation failed")
                output = io.StringIO()
                with patch("glob.glob", return_value=["scorehalo.whl"]), patch(
                    "subprocess.run", side_effect=fake_run
                ) as runner:
                    with contextlib.redirect_stdout(output):
                        with self.assertRaises(subprocess.CalledProcessError):
                            exec(cells[4], {})
                self.assertEqual(runner.call_count, 1)
                self.assertIn("wheel installation failed", output.getvalue())

    def test_successful_install_reaches_doctor(self):
        for label, cells in self.cells.items():
            with self.subTest(source=label):
                def fake_run(cmd, **kwargs):
                    return subprocess.CompletedProcess(cmd, 0, "ok", "")
                with patch("glob.glob", return_value=["scorehalo.whl"]), patch(
                    "subprocess.run", side_effect=fake_run
                ) as runner:
                    with contextlib.redirect_stdout(io.StringIO()):
                        exec(cells[4], {})
                self.assertEqual(runner.call_count, 2)
                self.assertEqual(
                    runner.call_args_list[1].args[0], ["scorehalo", "doctor"])


if __name__ == "__main__":
    unittest.main()
