#!/usr/bin/env python3
"""Write the Kaggle kernel notebook for the ScoreHalo GPU bundle.

Kept as a generator so the notebook is reviewable as ordinary Python and the
JSON can never drift out of shape. Run:  python3 kaggle/make_notebook.py
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "notebook.ipynb"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(True)}


def code(text: str) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": text.strip("\n").splitlines(True),
    }


CELLS = [
    md(
        """
# ScoreHalo on a free Kaggle GPU — does it actually use the T4?

**What this is.** A private, self-contained test of the ScoreHalo pipeline on the
Tesla T4 that Kaggle attaches. The point is not "it ran" — it is **"the GPU was
really doing the work"**, which is a different claim and one that homr can
silently violate: it falls back to the CPU without failing.

**Inputs** come from the attached private dataset, nothing is downloaded:
`scorehalo-*.whl` (ScoreHalo), `segnet_*.onnx` / `encoder_*.onnx` /
`decoder_*.onnx` (fp32 **and** fp16 weights — the fp16 set is what homr uses on
CUDA), `page-*.png` (three synthetic 300-dpi pages; page 1 is the fixture from the
earlier probe, already known-good on Kaggle). The dataset is flat on purpose — see
its README.

**Honest limits, stated up front:**

- **oemer cannot use this GPU.** Its `inference.py` hardcodes
  `providers = ["CPUExecutionProvider"]` (CoreML excepted), so a T4 buys oemer
  nothing until that line is patched. Only homr benefits.
- These pages are *generated*, so this measures **speed**, not accuracy.
  Accuracy against a real scan is a separate, unproven question.
- Kaggle's free tier gives roughly 30 GPU-hours a week; a long run can be
  killed mid-way, which is why ScoreHalo's resume-by-manifest matters.
"""
    ),
    code(
        """
# --- 1. What did Kaggle actually give us? -----------------------------------
# Every probe is guarded. An unguarded `nvidia-smi` is what killed v1.
import importlib, json, os, shutil, subprocess, sys

facts = {
    "python": sys.version.split()[0],
    "nvidia_smi": bool(shutil.which("nvidia-smi")),
    "NVIDIA_VISIBLE_DEVICES": os.environ.get("NVIDIA_VISIBLE_DEVICES", "<unset>"),
    "CUDA_VISIBLE_DEVICES": os.environ.get("CUDA_VISIBLE_DEVICES", "<unset>"),
}

for mod in ("torch", "numpy", "cv2", "PIL", "onnxruntime"):
    try:
        m = importlib.import_module(mod)
        facts[mod] = getattr(m, "__version__", "present")
    except Exception as e:
        facts[mod] = f"MISSING ({type(e).__name__})"

try:
    import torch
    facts["torch_cuda_available"] = bool(torch.cuda.is_available())
    if torch.cuda.is_available():
        facts["device_name"] = torch.cuda.get_device_name(0)
        facts["vram_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)
        facts["capability"] = ".".join(map(str, torch.cuda.get_device_capability(0)))
except Exception as e:
    facts["torch_cuda_error"] = f"{type(e).__name__}: {e}"

try:
    import onnxruntime as ort
    facts["ort_providers_before"] = ort.get_available_providers()
except Exception as e:
    facts["ort_before_error"] = f"{type(e).__name__}: {e}"

print(json.dumps(facts, indent=2))

# What did the dataset give us? Kaggle has changed the mount layout at least
# once (classic /kaggle/input/<slug>/ vs /kaggle/input/datasets/<owner>/<slug>/),
# so print the whole tree -- a depth cap is how the first run hid the files and
# made three cells fail on empty globs.
print()
total = 0
for root, dirs, files in os.walk("/kaggle/input"):
    depth = root.count(os.sep) - "/kaggle/input".count(os.sep)
    if depth > 4:
        dirs[:] = []
        continue
    total += len(files)
    print("  " * depth + os.path.basename(root) + f"/  ({len(files)} files)")
print("total files under /kaggle/input:", total)
"""
    ),
    code(
        """
# --- 2. Install a GPU-capable ONNX Runtime ----------------------------------
# The image ships torch+CUDA but usually the CPU build of onnxruntime. The two
# packages both own the `onnxruntime` module, so the CPU one must go first.
# `--no-deps` is deliberate: it keeps the image's numpy/cv2/Pillow untouched,
# which is what breaks when pip is allowed to re-resolve them.
import subprocess, sys

def run(*args):
    print("$", " ".join(args))
    p = subprocess.run(args, capture_output=True, text=True)
    tail = (p.stdout + p.stderr).strip().splitlines()[-12:]
    print("\\n".join(tail))
    p.check_returncode()
    return p.returncode

run(sys.executable, "-m", "pip", "uninstall", "-y", "-q", "onnxruntime", "onnxruntime-gpu")
rc = run(sys.executable, "-m", "pip", "install", "-q", "--no-deps",
          "onnxruntime-gpu==1.31.1", "homr==0.7.0")
# homr is installed with --no-deps above. Install these runtime
# dependencies explicitly; musicxml is imported by its XML generator.
rc2 = run(sys.executable, "-m", "pip", "install", "-q",
          "rapidocr==3.10.0", "requests", "musicxml")
print("pip rc =", rc, rc2)

# Verify in a fresh interpreter: a stale import would lie to us.
probe = subprocess.run(
    [sys.executable, "-c",
     "import onnxruntime as o; print(o.__version__); print(o.get_available_providers())"],
    capture_output=True, text=True)
print(probe.stdout.strip() or probe.stderr.strip())
probe.check_returncode()
CUDA_OK = "CUDAExecutionProvider" in probe.stdout
print()
print("CUDAExecutionProvider available:", CUDA_OK)
if not CUDA_OK:
    print("!! No CUDA EP. homr will run on the CPU and this run measures nothing new.")
"""
    ),
    code(
        """
# --- 3. Put the weights where homr looks for them ---------------------------
# homr keeps its ONNX files inside its own package directory, so "shipping the
# models" means copying them into site-packages after install. Doing this from
# the dataset means no `homr --init` download is needed -- v2 of the probe died
# on DNS, and this removes that whole failure mode.
import glob, os, shutil, sys

import homr

pkg = os.path.dirname(homr.__file__)
# The dataset is flat (see the dataset README): routing is by filename prefix,
# because `kaggle datasets create` silently drops subdirectories by default.
sources = sorted(glob.glob("/kaggle/input/**/*.onnx", recursive=True))
print(f"homr package : {pkg}")
print(f"onnx in dataset: {len(sources)}")

def subdir_for(name):
    if name.startswith("segnet"):
        return "segmentation"
    if name.startswith(("encoder", "decoder")):
        return "transformer"
    return None

copied = 0
for src in sources:
    name = os.path.basename(src)
    sub = subdir_for(name)
    if sub is None:
        print("skipping unrecognised weight:", name)
        continue
    dst = os.path.join(pkg, sub, name)
    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
        continue
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    copied += 1
print("copied:", copied)

have = sorted(os.path.basename(p) for p in glob.glob(os.path.join(pkg, "**", "*.onnx"), recursive=True))
print("weights present:")
for name in have:
    print("   ", name)
# Check actual paths configured by the installed homr runtime.
from homr.segmentation.config import segnet_path_onnx, segnet_path_onnx_fp16
from homr.transformer.configs import default_config

paths = default_config.filepaths
required_models = [
    segnet_path_onnx, segnet_path_onnx_fp16,
    paths.encoder_path, paths.encoder_path_fp16,
    paths.decoder_path, paths.decoder_path_fp16,
]
missing_models = [
    p for p in required_models
    if not os.path.isfile(p) or os.path.getsize(p) == 0
]
print("required runtime model paths:", required_models)
if missing_models:
    raise RuntimeError(
        "Missing or empty required homr models; rebuild the dataset: "
        + ", ".join(missing_models)
    )
print("Required runtime models present and nonempty:", len(required_models))
"""
    ),
    code(
        """
# --- 4. Install ScoreHalo itself and let it self-report ---------------------
import glob, subprocess, sys

wheels = glob.glob("/kaggle/input/**/scorehalo-*.whl", recursive=True)
print("wheel(s):", wheels)
if len(wheels) != 1:
    raise RuntimeError(
        f"Expected exactly one ScoreHalo wheel; found {len(wheels)}"
    )
p = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", *wheels],
                   capture_output=True, text=True)
print((p.stdout + p.stderr).strip()[-600:] or "(no pip output)")
p.check_returncode()

print()
p = subprocess.run(["scorehalo", "doctor"], capture_output=True, text=True)
print(p.stdout.strip() or p.stderr.strip())
"""
    ),
    code(
        """
# --- 5. Run the pipeline on the three pages, and time it --------------------
# `run` is the one-command path: ingest -> triage -> recognise -> join -> export.
# Verovio/cairosvg are not in this image, so --render/--pdf are left off; the
# MusicXML is the deliverable here.
import glob, os, shutil, subprocess, time

pages = sorted(glob.glob("/kaggle/input/**/page-*.png", recursive=True))
if not pages:
    raise ValueError("No input pages found matching /kaggle/input/**/page-*.png")
work = "/kaggle/working/work"
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work, exist_ok=True)
print("pages:", [os.path.basename(p) for p in pages])

status_path = "/kaggle/working/pipeline_returncode.txt"
if os.path.exists(status_path):
    os.remove(status_path)

wall_path = "/kaggle/working/wall_seconds.txt"
if os.path.exists(wall_path):
    os.remove(wall_path)

for log_path in (
    "/kaggle/working/pipeline_stdout.txt",
    "/kaggle/working/pipeline_stderr.txt",
):
    if os.path.exists(log_path):
        os.remove(log_path)

t0 = time.perf_counter()
p = subprocess.run(["scorehalo", "run", *pages, "-b", "homr", "-w", work],
                   capture_output=True, text=True)
wall = time.perf_counter() - t0
with open(status_path, "w") as f:
    f.write(str(p.returncode))

with open("/kaggle/working/pipeline_stdout.txt", "w", encoding="utf-8") as f:
    f.write(p.stdout)
with open("/kaggle/working/pipeline_stderr.txt", "w", encoding="utf-8") as f:
    f.write(p.stderr)

print(p.stdout.strip()[-4000:])
if p.returncode != 0:
    print("---- stderr ----")
    print(p.stderr.strip()[-3000:])
print()
print(f"rc={p.returncode}  wall={wall:.1f}s")
with open("/kaggle/working/wall_seconds.txt", "w") as f:
    f.write(f"{wall:.2f}")
"""
    ),
    code(
        """
# --- 6. Report fallback warnings without claiming proof of GPU execution ---
# Neither throughput nor absence of warnings establishes inference placement.
import glob, json, os

CPU_BASELINE_S_PER_PAGE = 58.0   # homr, 4-core Oland, 300-dpi page (~58 s/page)

manifest_path = "/kaggle/working/work/manifest.json"
m = {}
manifest_available = False
manifest_error = None
try:
    with open(manifest_path, encoding="utf-8") as f:
        candidate = json.load(f)
    if not isinstance(candidate, dict):
        raise ValueError("Manifest must be an object")
    joined = candidate.get("joined")
    if joined is not None and not isinstance(joined, str):
        raise ValueError("Manifest joined must be a string or null")
    count = candidate.get("skipped_count", 0)
    if type(count) is not int or count < 0:
        raise ValueError(
            "Manifest skipped_count must be a nonnegative integer")
    items = candidate.get("pages", [])
    if not isinstance(items, list):
        raise ValueError("Manifest pages must be a list")
    for i, page in enumerate(items):
        if not isinstance(page, dict):
            raise ValueError(f"Manifest pages[{i}] must be an object")
        if "ok" in page and not isinstance(page["ok"], bool):
            raise ValueError(
                f"Manifest pages[{i}].ok must be a boolean")
        if "skipped" in page and not isinstance(page["skipped"], bool):
            raise ValueError(
                f"Manifest pages[{i}].skipped must be a boolean")
        warnings = page.get("warnings")
        if warnings is not None and not isinstance(warnings, list):
            raise ValueError(
                f"Manifest pages[{i}].warnings must be a list or null")
        refs = page.get("engine_logs")
        if refs is not None and not isinstance(refs, dict):
            raise ValueError(
                f"Manifest pages[{i}].engine_logs must be an object or null")
    m = candidate
    manifest_available = True
except (OSError, UnicodeError, ValueError) as exc:
    manifest_error = f"{type(exc).__name__}: {exc}"
pages = m.get("pages", [])
import math

wall = None
wall_seconds_error = None
try:
    with open("/kaggle/working/wall_seconds.txt") as f:
        parsed_wall = float(f.read().strip())
    if not math.isfinite(parsed_wall) or parsed_wall < 0:
        raise ValueError("Wall time must be finite and nonnegative")
    wall = parsed_wall
except (OSError, UnicodeError, ValueError) as exc:
    wall_seconds_error = f"{type(exc).__name__}: {exc}"

pipeline_returncode = None
pipeline_status_error = None
try:
    with open("/kaggle/working/pipeline_returncode.txt") as f:
        pipeline_returncode = int(f.read().strip())
except (OSError, UnicodeError, ValueError) as exc:
    pipeline_status_error = f"{type(exc).__name__}: {exc}"

pipeline_exit_status = (
    "unknown" if pipeline_returncode is None
    else "succeeded" if pipeline_returncode == 0
    else "failed"
)

# homr has three distinct ways of quietly leaving the GPU, and only the third
# says "CPU". All three have to be caught or the verdict is worthless:
#   segnet:    "Error while trying to load model on the GPU"
#   decoder:   "Going on without GPU support"
#   decoder:   "Onnxruntime is not using GPU and therefore falling back to CPU"
FALLBACK_MARKERS = (
    "error while trying to load model on the gpu",
    "going on without gpu support",
    "not using gpu",
    "falling back to cpu",
    "no gpu execution provider available, running on the cpu instead",
    "error while trying to load model on coreml, falling back to the cpu",
    "could not create the coreml encoder session, using the cpu instead",
)
# Only diagnostic text is fallback evidence; paths and metadata are not.
diagnostic_messages = []
for page in pages:
    diagnostic_messages.extend(
        message for message in (page.get("warnings") or [])
        if isinstance(message, str)
    )
    error = page.get("error")
    if isinstance(error, str):
        diagnostic_messages.append(error)

fell_back = any(
    marker in message.lower()
    for message in diagnostic_messages
    for marker in FALLBACK_MARKERS
)

from pathlib import Path

fallback_log_matches = []
engine_logs_checked = []
engine_logs_unavailable = []
manifest_dir = Path(manifest_path).parent

for page in pages:
    if page.get("skipped"):
        continue
    references = page.get("engine_logs") or {}
    for stream in ("stdout", "stderr"):
        reference = references.get(stream)
        entry = {"page": page.get("index"), "stream": stream}
        if not reference:
            engine_logs_unavailable.append(
                dict(entry, reason="no log reference"))
            continue
        entry["path"] = reference
        try:
            log_path = Path(reference)
            if not log_path.is_absolute():
                log_path = manifest_dir / log_path
            text = log_path.read_text(encoding="utf-8").lower()
        except (OSError, UnicodeError, TypeError, ValueError) as exc:
            engine_logs_unavailable.append(
                dict(entry, reason=f"{type(exc).__name__}: {exc}"))
            continue
        engine_logs_checked.append(entry)
        markers = [marker for marker in FALLBACK_MARKERS if marker in text]
        if markers:
            fallback_log_matches.append(dict(entry, markers=markers))
            fell_back = True

recognised = [p for p in pages if p.get("ok")]
verdict = {
    "pipeline_returncode": pipeline_returncode,
    "pipeline_exit_status": pipeline_exit_status,
    "pipeline_status_error": pipeline_status_error,
    "manifest_available": manifest_available,
    "manifest_error": manifest_error,
    "pages": len(pages) if manifest_available else None,
    "ok": len(recognised) if manifest_available else None,
    "skipped": m.get("skipped_count", 0) if manifest_available else None,
    "joined": bool(m.get("joined")) if manifest_available else None,
    "wall_seconds": round(wall, 1) if wall is not None else None,
    "wall_seconds_error": wall_seconds_error,
    "seconds_per_page": round(wall / len(recognised), 1)
        if recognised and wall is not None else None,
    "cpu_baseline_s_per_page": CPU_BASELINE_S_PER_PAGE,
    "speedup_vs_cpu_baseline": round(CPU_BASELINE_S_PER_PAGE / (wall / len(recognised)), 2)
        if recognised and wall else None,
    "homr_warned_about_cpu_fallback": fell_back,
    "fallback_log_matches": fallback_log_matches,
    "engine_logs_checked": engine_logs_checked,
    "engine_logs_unavailable": engine_logs_unavailable,
    "gpu_inference_verified": False,
    "source_review": "not_performed",
}
print(json.dumps(verdict, indent=2))
if pipeline_exit_status == "failed":
    print(f"RUN STATUS: pipeline failed (rc={pipeline_returncode}); "
          "any recognized pages are partial results.")
elif pipeline_exit_status == "unknown":
    print("RUN STATUS: pipeline exit status unknown; "
          "successful completion is not established.")
else:
    print("RUN STATUS: pipeline command exited successfully; "
          "accuracy and GPU execution remain separate checks.")
if engine_logs_unavailable:
    print("EVIDENCE: some engine logs are unavailable; "
          "fallback checking is incomplete.")
print()
for p in pages:
    print(f"  page {p.get('index')}: ok={p.get('ok')} "
          f"measures={p.get('measures')} notes={p.get('notes')} "
          f"decision={p.get('decision')}")
    for w in (p.get("warnings") or [])[:1]:
        print("      warn:", str(w)[:200])

print()
if not manifest_available:
    print("VERDICT: manifest unavailable; recognition results and "
          "fallback checking are incomplete; GPU inference remains unverified.")
elif fell_back:
    print("VERDICT: CPU-fallback warning detected; some inference may have used CPU.")
elif verdict["ok"] == 0:
    print("VERDICT: nothing recognised -- read the log above before trusting any timing.")
else:
    print("VERDICT: no CPU-fallback warning detected; GPU inference remains unverified.")

with open("/kaggle/working/verdict.json", "w") as f:
    json.dump(verdict, f, indent=2)
print()
print("outputs:", sorted(os.path.basename(p) for p in glob.glob("/kaggle/working/*")))
"""
    ),
    md(
        """
## Reading the result

`pipeline_returncode` records the recognition command's exit code.
`pipeline_exit_status` is succeeded, failed, or unknown. A zero exit
code does not prove transcription accuracy or GPU execution. Missing
or unreadable status evidence is reported in `pipeline_status_error`.

`seconds_per_page` is a timing measurement. The CPU baseline is a historical
reference, not a CPU measurement from this run. Speed does not prove GPU use.

`homr_warned_about_cpu_fallback` searches manifest text and referenced engine
stdout/stderr logs for known warning markers. `fallback_log_matches` records
log matches; `engine_logs_checked` records readable streams.
`engine_logs_unavailable` records missing references or unreadable streams for
non-skipped pages. Unavailable logs are missing evidence, not clean evidence.
No warning detected does not mean no fallback occurred.

`gpu_inference_verified` remains `false`: this notebook does not collect actual
inference-session placement or execution profiles. Hardware and provider
availability alone do not establish where recognition operations ran.

`source_review` remains `not_performed`: processing success does not establish
that the transcription matches its input image.

"""
    ),
]


def main() -> None:
    nb = {
        "cells": CELLS,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.11"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    OUT.write_text(json.dumps(nb, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(CELLS)} cells)")


if __name__ == "__main__":
    main()
