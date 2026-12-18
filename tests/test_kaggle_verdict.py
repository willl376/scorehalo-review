"""Exercise only the verdict cell; no installs, recognition, network or GPU."""
import ast
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

KAGGLE = Path(__file__).resolve().parents[1] / "kaggle"


class VerdictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "_verdict_generator", KAGGLE / "make_notebook.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        notebook = json.loads((KAGGLE / "notebook.ipynb").read_text(encoding="utf-8"))
        cls.sources = {}
        for label, cells in (("generator", gen.CELLS), ("notebook", notebook["cells"])):
            candidates = ["".join(c["source"]) for c in cells
                          if c["cell_type"] == "code"
                          and "homr_warned_about_cpu_fallback" in "".join(c["source"])]
            if len(candidates) != 1:
                raise AssertionError(f"Expected one verdict cell in {label}")
            cls.sources[label] = candidates[0]

    def run_case(
        self, manifest, wall="45.17", logs=None, returncode=None,
        stale_verdict=False, raw_manifest=None,
    ):
        results = []
        for label, source in self.sources.items():
            with self.subTest(source=label), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "work").mkdir()
                if raw_manifest is not None:
                    (root / "work/manifest.json").write_text(
                        raw_manifest, encoding="utf-8")
                elif manifest is not None:
                    (root / "work/manifest.json").write_text(
                        json.dumps(manifest), encoding="utf-8")
                if wall is not None:
                    (root / "wall_seconds.txt").write_text(
                        wall, encoding="utf-8")
                if stale_verdict:
                    (root / "verdict.json").write_text(
                        json.dumps({"stale_sentinel": True}),
                        encoding="utf-8")
                for relative, contents in (logs or {}).items():
                    log_path = root / "work" / relative
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    log_path.write_text(contents, encoding="utf-8")
                if returncode is not None:
                    (root / "pipeline_returncode.txt").write_text(
                        str(returncode), encoding="utf-8")
                tree = ast.parse(source)
                class LocalPaths(ast.NodeTransformer):
                    def visit_Constant(self, node):
                        if isinstance(node.value, str) and node.value.startswith("/kaggle/working"):
                            return ast.copy_location(ast.Constant(
                                temp + node.value[len("/kaggle/working"):]), node)
                        return node
                tree = ast.fix_missing_locations(LocalPaths().visit(tree))
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    exec(compile(tree, "<verdict-test>", "exec"), {})
                verdict = json.loads((root / "verdict.json").read_text(encoding="utf-8"))
                self.assertIs(verdict["gpu_inference_verified"], False)
                self.assertEqual(verdict["source_review"], "not_performed")
                self.assertNotIn("GPU path exercised", output.getvalue())
                self.assertNotIn("the GPU was not doing the work", output.getvalue())
                results.append((verdict, output.getvalue()))
        return results

    def test_missing_timing_replaces_stale_verdict(self):
        for verdict, output in self.run_case(
                {"pages": [{"ok": True}]},
                wall=None, stale_verdict=True):
            self.assertNotIn("stale_sentinel", verdict)
            self.assertIsNone(verdict["wall_seconds"])
            self.assertIsNone(verdict["seconds_per_page"])
            self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
            self.assertIsInstance(verdict["wall_seconds_error"], str)
            self.assertIn(
                "FileNotFoundError", verdict["wall_seconds_error"])
            self.assertEqual(verdict["pipeline_exit_status"], "unknown")
            self.assertIn("exit status unknown", output)

    def test_invalid_timing_is_unavailable(self):
        for raw in ("", "   ", "not-a-number", "-1", "nan", "inf", "-inf"):
            with self.subTest(wall=repr(raw)):
                for verdict, output in self.run_case(
                        {"pages": [{"ok": True}]},
                        wall=raw, returncode=2, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIsNone(verdict["wall_seconds"])
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertIsInstance(
                        verdict["wall_seconds_error"], str)
                    self.assertTrue(verdict["wall_seconds_error"])
                    self.assertEqual(verdict["pipeline_returncode"], 2)
                    self.assertEqual(
                        verdict["pipeline_exit_status"], "failed")
                    self.assertIn("pipeline failed (rc=2)", output)

    def test_invalid_manifest_structure_replaces_stale_verdict(self):
        cases = ("[]", "null", '{"pages": null}', '{"pages": [null]}')
        for raw in cases:
            with self.subTest(raw_manifest=raw):
                for verdict, output in self.run_case(
                        None, raw_manifest=raw,
                        returncode=2, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIsInstance(verdict["manifest_error"], str)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_returncode"], 2)
                    self.assertEqual(verdict["pipeline_exit_status"], "failed")
                    self.assertIn("pipeline failed (rc=2)", output)
                    self.assertIn("manifest unavailable", output.lower())
                    self.assertNotIn("nothing recognised", output.lower())

    def test_malformed_manifest_replaces_stale_verdict(self):
        for verdict, output in self.run_case(
                None, raw_manifest='{"pages": [',
                returncode=2, stale_verdict=True):
            self.assertNotIn("stale_sentinel", verdict)
            self.assertIs(verdict["manifest_available"], False)
            self.assertIsInstance(verdict["manifest_error"], str)
            self.assertIn("JSONDecodeError", verdict["manifest_error"])
            for field in ("pages", "ok", "skipped", "joined"):
                self.assertIsNone(verdict[field], field)
            self.assertIsNone(verdict["seconds_per_page"])
            self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
            self.assertEqual(verdict["pipeline_exit_status"], "failed")
            self.assertIn("pipeline failed (rc=2)", output)
            self.assertIn("manifest unavailable", output.lower())
            self.assertNotIn("nothing recognised", output.lower())

    def test_success_does_not_prove_gpu_execution(self):
        for verdict, output in self.run_case({"pages": [{"ok": True}], "joined": "score.musicxml"}):
            self.assertEqual(verdict["ok"], 1)
            self.assertIs(verdict["homr_warned_about_cpu_fallback"], False)
            self.assertIn("GPU inference remains unverified", output)

    def test_each_known_fallback_marker(self):
        for marker in ("Error while trying to load model on the GPU",
                       "Going on without GPU support", "Onnxruntime is not using GPU",
                       "falling back to CPU",
                       "No GPU execution provider available, running on the CPU instead",
                       "Error while trying to load model on CoreML, falling back to the CPU",
                       "Could not create the CoreML encoder session, using the CPU instead"):
            with self.subTest(marker=marker):
                for verdict, output in self.run_case(
                        {"pages": [{"ok": True, "warnings": [marker]}]}):
                    self.assertIs(verdict["homr_warned_about_cpu_fallback"], True)
                    self.assertIn("CPU-fallback warning detected", output)

    def test_nonboolean_ok_is_not_recognition_success(self):
        for value in ("false", 1):
            with self.subTest(ok=value):
                manifest = {"pages": [{"index": 1, "ok": value}]}
                for verdict, output in self.run_case(
                        manifest, returncode=0, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    self.assertIn("ok", verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_exit_status"], "succeeded")
                    self.assertIn("manifest unavailable", output.lower())

    def test_invalid_joined_type_replaces_stale_verdict(self):
        for value in (True, False, 0, 1, [], {}, ["score.musicxml"],
                      {"path": "score.musicxml"}):
            with self.subTest(joined=value):
                manifest = {"pages": [{"ok": True}], "joined": value}
                for verdict, output in self.run_case(
                        manifest, returncode=0, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    self.assertIn(
                        "joined must be a string or null",
                        verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_returncode"], 0)
                    self.assertEqual(
                        verdict["pipeline_exit_status"], "succeeded")
                    self.assertIn("manifest unavailable", output.lower())

    def test_valid_joined_values_preserve_summary(self):
        cases = (
            ({}, False),
            ({"joined": None}, False),
            ({"joined": ""}, False),
            ({"joined": "score.musicxml"}, True),
            ({"joined": "false"}, True),
        )
        for fields, expected in cases:
            with self.subTest(fields=fields):
                manifest = {"pages": [{"ok": True}], **fields}
                for verdict, _ in self.run_case(manifest, returncode=0):
                    self.assertIs(verdict["manifest_available"], True)
                    self.assertIsNone(verdict["manifest_error"])
                    self.assertIs(verdict["joined"], expected)
                    self.assertEqual(verdict["ok"], 1)

    def test_valid_skipped_counts_are_preserved(self):
        for count in (0, 2):
            with self.subTest(skipped_count=count):
                manifest = {"pages": [], "skipped_count": count}
                for verdict, _ in self.run_case(manifest):
                    self.assertIs(verdict["manifest_available"], True)
                    self.assertIsNone(verdict["manifest_error"])
                    self.assertIs(type(verdict["skipped"]), int)
                    self.assertEqual(verdict["skipped"], count)

    def test_invalid_skipped_count_is_rejected(self):
        for value in (-1, "2", True):
            with self.subTest(skipped_count=value):
                manifest = {
                    "pages": [{"ok": True}],
                    "skipped_count": value,
                }
                for verdict, output in self.run_case(
                        manifest, returncode=0, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    self.assertIn("skipped_count", verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_exit_status"], "succeeded")
                    self.assertIn("manifest unavailable", output.lower())

    def test_no_recognized_pages(self):
        for verdict, output in self.run_case({"pages": [{"ok": False}]}):
            self.assertEqual(verdict["ok"], 0)
            self.assertIsNone(verdict["seconds_per_page"])
            self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
            self.assertIn("nothing recognised", output)

    def test_missing_manifest(self):
        for verdict, output in self.run_case(None, stale_verdict=True):
            self.assertNotIn("stale_sentinel", verdict)
            self.assertIs(verdict["manifest_available"], False)
            self.assertIn("FileNotFoundError", verdict["manifest_error"])
            for field in ("pages", "ok", "skipped", "joined"):
                self.assertIsNone(verdict[field], field)
            self.assertIsNone(verdict["seconds_per_page"])
            self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
            self.assertIn("manifest unavailable", output.lower())
            self.assertNotIn("nothing recognised", output.lower())

    def test_zero_wall_time_does_not_divide_by_zero(self):
        for verdict, _ in self.run_case({"pages": [{"ok": True}]}, wall="0"):
            self.assertIsNone(verdict["speedup_vs_cpu_baseline"])

    def test_speedup_is_not_gpu_proof(self):
        for verdict, _ in self.run_case({"pages": [{"ok": True}]}, wall="0.1"):
            self.assertGreater(verdict["speedup_vs_cpu_baseline"], 100)
            self.assertIs(verdict["gpu_inference_verified"], False)


    def test_log_only_fallback_in_each_stream(self):
        for stream in ("stdout", "stderr"):
            path = f"logs/page-001.homr.{stream}.log"
            manifest = {"pages": [{
                "index": 1, "ok": True, "engine_logs": {stream: path}
            }]}
            text = "Going on without GPU support\n" + "x" * 5000
            for verdict, output in self.run_case(
                    manifest, logs={path: text}):
                self.assertTrue(verdict["homr_warned_about_cpu_fallback"])
                self.assertEqual(len(verdict["fallback_log_matches"]), 1)
                self.assertEqual(
                    verdict["fallback_log_matches"][0]["stream"], stream)
                self.assertIn("CPU-fallback warning detected", output)

    def test_invalid_engine_logs_structure_replaces_stale_verdict(self):
        for references in (["logs/page.log"], "logs/page.log", 7):
            with self.subTest(engine_logs=references):
                manifest = {"pages": [{
                    "index": 1, "ok": True, "engine_logs": references
                }]}
                for verdict, output in self.run_case(
                        manifest, returncode=2, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    self.assertIn("engine_logs", verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_exit_status"], "failed")
                    self.assertIn("manifest unavailable", output.lower())

    def test_invalid_warnings_structure_replaces_stale_verdict(self):
        for warnings in ({"message": "example warning"}, 7):
            with self.subTest(warnings=warnings):
                manifest = {"pages": [{
                    "index": 1, "ok": True, "warnings": warnings
                }]}
                for verdict, output in self.run_case(
                        manifest, returncode=2, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    self.assertIn("warnings", verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_exit_status"], "failed")
                    self.assertIn("manifest unavailable", output.lower())

    def test_fallback_marker_in_metadata_is_not_warning(self):
        marker = "falling back to CPU"
        cases = (
            ("joined", {"joined": f"{marker}/score.musicxml"}, {}),
            ("source", {}, {"source": f"{marker}/input.pdf"}),
            ("image", {}, {"image": f"{marker}/page.png"}),
            ("metadata", {"metadata": {"note": marker}}, {}),
            ("log_path", {}, {
                "engine_logs": {"stdout": f"logs/{marker}.log"}
            }),
        )
        for name, top_fields, page_fields in cases:
            with self.subTest(location=name):
                page = {
                    "index": 1, "ok": True,
                    "warnings": ["recognition completed"],
                    **page_fields,
                }
                manifest = {"pages": [page], **top_fields}
                logs = {
                    path: "recognition completed"
                    for path in page.get("engine_logs", {}).values()
                }
                for verdict, output in self.run_case(
                        manifest, logs=logs, returncode=0):
                    self.assertIs(verdict["manifest_available"], True)
                    self.assertIs(
                        verdict["homr_warned_about_cpu_fallback"], False)
                    self.assertEqual(verdict["fallback_log_matches"], [])
                    self.assertIn(
                        "VERDICT: no CPU-fallback warning detected; "
                        "GPU inference remains unverified.",
                        output.splitlines())
                    if name == "log_path":
                        self.assertEqual(
                            len(verdict["engine_logs_checked"]), 1)

    def test_fallback_marker_in_page_error_is_detected(self):
        manifest = {"pages": [{
            "index": 1,
            "ok": False,
            "error": "Decoder failed after Going on without GPU support",
        }]}
        for verdict, output in self.run_case(manifest, returncode=2):
            self.assertIs(verdict["manifest_available"], True)
            self.assertIs(
                verdict["homr_warned_about_cpu_fallback"], True)
            self.assertEqual(verdict["fallback_log_matches"], [])
            self.assertEqual(verdict["pipeline_exit_status"], "failed")
            self.assertIn("CPU-fallback warning detected", output)

    def test_clean_engine_logs(self):
        references = {
            stream: f"logs/page-001.homr.{stream}.log"
            for stream in ("stdout", "stderr")
        }
        manifest = {"pages": [{
            "index": 1, "ok": True, "engine_logs": references
        }]}
        logs = {path: "recognition completed" for path in references.values()}
        for verdict, _ in self.run_case(manifest, logs=logs):
            self.assertFalse(verdict["homr_warned_about_cpu_fallback"])
            self.assertEqual(len(verdict["engine_logs_checked"]), 2)
            self.assertEqual(verdict["engine_logs_unavailable"], [])
            self.assertEqual(verdict["fallback_log_matches"], [])

    def test_missing_engine_log_is_reported(self):
        manifest = {"pages": [{
            "index": 1, "ok": True,
            "engine_logs": {"stdout": "logs/missing.log"}
        }]}
        for verdict, output in self.run_case(manifest):
            self.assertFalse(verdict["homr_warned_about_cpu_fallback"])
            self.assertEqual(len(verdict["engine_logs_unavailable"]), 2)
            self.assertEqual(verdict["engine_logs_checked"], [])
            self.assertIn("fallback checking is incomplete", output)

    def test_unreadable_log_path_is_reported(self):
        manifest = {"pages": [{
            "index": 1, "ok": True, "engine_logs": {"stdout": "."}
        }]}
        for verdict, _ in self.run_case(manifest):
            self.assertEqual(len(verdict["engine_logs_unavailable"]), 2)
            self.assertEqual(verdict["engine_logs_checked"], [])

    def test_nonboolean_skipped_is_rejected(self):
        for value in ("false", 1):
            with self.subTest(skipped=value):
                manifest = {"pages": [{
                    "index": 1, "ok": True, "skipped": value
                }]}
                for verdict, output in self.run_case(
                        manifest, returncode=0, stale_verdict=True):
                    self.assertNotIn("stale_sentinel", verdict)
                    self.assertIs(verdict["manifest_available"], False)
                    self.assertIn("ValueError", verdict["manifest_error"])
                    self.assertIn("skipped", verdict["manifest_error"])
                    for field in ("pages", "ok", "skipped", "joined"):
                        self.assertIsNone(verdict[field], field)
                    self.assertIsNone(verdict["seconds_per_page"])
                    self.assertIsNone(verdict["speedup_vs_cpu_baseline"])
                    self.assertEqual(verdict["pipeline_exit_status"], "succeeded")
                    self.assertIn("manifest unavailable", output.lower())

    def test_skipped_page_does_not_require_engine_logs(self):
        manifest = {"pages": [{
            "index": 1, "ok": False, "skipped": True
        }]}
        for verdict, _ in self.run_case(manifest):
            self.assertEqual(verdict["engine_logs_unavailable"], [])



    def test_additional_fallback_messages_in_engine_logs(self):
        messages = (
            "No GPU execution provider available, running on the CPU instead",
            "Error while trying to load model on CoreML, falling back to the CPU",
            "Could not create the CoreML encoder session, using the CPU instead",
        )
        for message in messages:
            for stream in ("stdout", "stderr"):
                with self.subTest(message=message, stream=stream):
                    path = f"logs/page-001.homr.{stream}.log"
                    manifest = {"pages": [{
                        "index": 1,
                        "ok": True,
                        "engine_logs": {stream: path},
                    }]}
                    for verdict, output in self.run_case(
                            manifest, logs={path: message}):
                        self.assertTrue(
                            verdict["homr_warned_about_cpu_fallback"])
                        self.assertEqual(
                            len(verdict["fallback_log_matches"]), 1)
                        match = verdict["fallback_log_matches"][0]
                        self.assertEqual(match["stream"], stream)
                        self.assertIn(message.lower(), match["markers"])
                        self.assertIn("CPU-fallback warning detected", output)



    def test_zero_pipeline_exit_is_recorded(self):
        for verdict, output in self.run_case(
                {"pages": [{"ok": True}]}, returncode=0):
            self.assertEqual(verdict["pipeline_returncode"], 0)
            self.assertEqual(verdict["pipeline_exit_status"], "succeeded")
            self.assertIsNone(verdict["pipeline_status_error"])
            self.assertIn("pipeline command exited successfully", output)

    def test_failed_pipeline_preserves_partial_results(self):
        for verdict, output in self.run_case(
                {"pages": [{"ok": True}]}, returncode=2):
            self.assertEqual(verdict["pipeline_returncode"], 2)
            self.assertEqual(verdict["pipeline_exit_status"], "failed")
            self.assertEqual(verdict["ok"], 1)
            self.assertIn("pipeline failed (rc=2)", output)
            self.assertIn("partial results", output)

    def test_missing_pipeline_status_is_unknown(self):
        for verdict, output in self.run_case({"pages": [{"ok": True}]}):
            self.assertIsNone(verdict["pipeline_returncode"])
            self.assertEqual(verdict["pipeline_exit_status"], "unknown")
            self.assertIsNotNone(verdict["pipeline_status_error"])
            self.assertIn("exit status unknown", output)

    def test_invalid_pipeline_status_is_unknown(self):
        for raw in ("", "not-an-integer", "0.0"):
            with self.subTest(status=raw):
                for verdict, output in self.run_case(
                        {"pages": [{"ok": True}]}, returncode=raw):
                    self.assertIsNone(verdict["pipeline_returncode"])
                    self.assertEqual(verdict["pipeline_exit_status"], "unknown")
                    self.assertIsNotNone(verdict["pipeline_status_error"])
                    self.assertIn("exit status unknown", output)



if __name__ == "__main__":
    unittest.main()
