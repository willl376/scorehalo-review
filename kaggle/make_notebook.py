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
`wheels/` (ScoreHalo), `homr-models/` (fp32 **and** fp16 ONNX weights — the fp16
set is what homr uses on CUDA), `pages/` (three synthetic 300-dpi pages; page 1
is the fixture from the earlier probe, already known-good on Kaggle).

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

# What did the dataset give us?
print()
for root, dirs, files in os.walk("/kaggle/input"):
    depth = root.count(os.sep) - "/kaggle/input".count(os.sep)
    if depth > 2:
        dirs[:] = []
        continue
    print("  " * depth + os.path.basename(root) + f"/  ({len(files)} files)")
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
    return p.returncode

run(sys.executable, "-m", "pip", "uninstall", "-y", "-q", "onnxruntime", "onnxruntime-gpu")
rc = run(sys.executable, "-m", "pip", "install", "-q", "--no-deps",
          "onnxruntime-gpu==1.31.1", "homr==0.7.0")
print("pip rc =", rc)

# Verify in a fresh interpreter: a stale import would lie to us.
probe = subprocess.run(
    [sys.executable, "-c",
     "import onnxruntime as o; print(o.__version__); print(o.get_available_providers())"],
    capture_output=True, text=True)
print(probe.stdout.strip() or probe.stderr.strip())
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
sources = glob.glob("/kaggle/input/*/homr-models/**/*.onnx", recursive=True)
print(f"homr package : {pkg}")
print(f"onnx in dataset: {len(sources)}")

copied = 0
for src in sources:
    sub = os.path.basename(os.path.dirname(src))          # segmentation | transformer
    dst = os.path.join(pkg, sub, os.path.basename(src))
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
fp16 = [n for n in have if "fp16" in n]
print()
print("fp16 (CUDA) weights present:", len(fp16), "/ 3 expected")
if len(fp16) < 3:
    print("!! Missing fp16 weights -> homr cannot use the GPU path. Rebuild the dataset.")
"""
    ),
    code(
        """
# --- 4. Install ScoreHalo itself and let it self-report ---------------------
import glob, subprocess, sys

wheels = glob.glob("/kaggle/input/*/wheels/scorehalo-*.whl")
print("wheel(s):", wheels)
p = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", *wheels],
                   capture_output=True, text=True)
print((p.stdout + p.stderr).strip()[-600:] or "installed")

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

pages = sorted(glob.glob("/kaggle/input/*/pages/*.png"))
work = "/kaggle/working/work"
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work, exist_ok=True)
print("pages:", [os.path.basename(p) for p in pages])

t0 = time.perf_counter()
p = subprocess.run(["scorehalo", "run", *pages, "-b", "homr", "-w", work],
                   capture_output=True, text=True)
wall = time.perf_counter() - t0

print(p.stdout.strip()[-4000:])
if p.returncode != 0:
    print("---- stderr ----")
    print(p.stderr.strip()[-3000:])
print()
print(f"rc={p.returncode}  wall={wall:.1f}s")
open("/kaggle/working/wall_seconds.txt", "w").write(f"{wall:.2f}")
"""
    ),
    code(
        """
# --- 6. Verdict: was the GPU actually used? ---------------------------------
# This is the question the notebook exists to answer. Two independent signals:
#   (a) homr warns "Onnxruntime is not using GPU" when it silently falls back;
#   (b) throughput, compared with the measured CPU baseline on the Oland.
import glob, json, os

CPU_BASELINE_S_PER_PAGE = 58.0   # homr, 4-core Oland, 300-dpi page (~58 s/page)

manifest_path = "/kaggle/working/work/manifest.json"
m = json.load(open(manifest_path)) if os.path.exists(manifest_path) else {}
pages = m.get("pages", [])
wall = float(open("/kaggle/working/wall_seconds.txt").read().strip() or 0)

blob = json.dumps(m).lower()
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
)
fell_back = any(marker in blob for marker in FALLBACK_MARKERS)

recognised = [p for p in pages if p.get("ok")]
verdict = {
    "pages": len(pages),
    "ok": len(recognised),
    "skipped": m.get("skipped_count", 0),
    "joined": bool(m.get("joined")),
    "wall_seconds": round(wall, 1),
    "seconds_per_page": round(wall / len(recognised), 1) if recognised else None,
    "cpu_baseline_s_per_page": CPU_BASELINE_S_PER_PAGE,
    "speedup_vs_cpu_baseline": round(CPU_BASELINE_S_PER_PAGE / (wall / len(recognised)), 2)
        if recognised and wall else None,
    "homr_warned_about_cpu_fallback": fell_back,
}
print(json.dumps(verdict, indent=2))
print()
for p in pages:
    print(f"  page {p.get('index')}: ok={p.get('ok')} "
          f"measures={p.get('measures')} notes={p.get('notes')} "
          f"decision={p.get('decision')}")
    for w in (p.get("warnings") or [])[:1]:
        print("      warn:", str(w)[:200])

print()
if fell_back:
    print("VERDICT: homr FELL BACK TO CPU -- the GPU was not doing the work.")
elif verdict["ok"] == 0:
    print("VERDICT: nothing recognised -- read the log above before trusting any timing.")
else:
    print("VERDICT: no CPU-fallback warning; GPU path exercised.")

json.dump(verdict, open("/kaggle/working/verdict.json", "w"), indent=2)
print()
print("outputs:", sorted(os.path.basename(p) for p in glob.glob("/kaggle/working/*")))
"""
    ),
    md(
        """
## Reading the result

The number that matters is `seconds_per_page` against the CPU baseline of ~58 s
on this machine's 4 cores. A working T4 should land far below that.

If `homr_warned_about_cpu_fallback` is `true`, the run says nothing about the
GPU regardless of what `onnxruntime.get_available_providers()` printed — that is
the whole reason this notebook checks both.

**What this does not prove:** that ScoreHalo transcribes *correctly*. The pages
are synthetic and generated from a LilyPond file, so there is no scan to compare
against. Speed was the open question here; accuracy on real scans remains
unmeasured by any automated check in the project.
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
