# Kaggle GPU bundle

Push ScoreHalo to Kaggle so the OMR engines run on a free Tesla T4 instead of
this machine's four cores.

Everything here is **staging + instructions**. The binaries never enter git: the
bundle is assembled on demand into `~/kaggle/scorehalo-gpu/` by
`build_bundle.py`, and `.gitignore` keeps that out of the tree.

## Why a bundle at all

Three facts decide the design:

1. **homr keeps its ONNX weights inside its own package directory.** "Shipping
   the models" therefore means copying them into `site-packages/homr/` after
   `pip install`. There is no model-path environment variable to point elsewhere.
2. **homr needs a different weight set per execution provider** — `*_fp16.onnx`
   on CUDA, the fp32 files on CPU. A bundle with only one set fails on the other
   path, and the CUDA failure looks like a plain exception at session creation.
3. **The earlier Kaggle probe died on DNS** (`Temporary failure in name
   resolution`). So the bundle carries the wheel *and* the weights, and the
   notebook never needs the network to *run*. It still uses the network once, to
   `pip install onnxruntime-gpu` — the Kaggle image ships torch+CUDA but usually
   the CPU build of onnxruntime.

## Build

```bash
cd ~/scorehalo
.venv/bin/python kaggle/make_notebook.py          # notebook.ipynb from make_notebook.py

# fp16 weights (once): the local install only has the fp32 set
.venv/bin/python -c "from homr.main import download_weights; download_weights(True, True, False)"

.venv/bin/python kaggle/build_bundle.py \
    --out ~/kaggle/scorehalo-gpu --username <your-kaggle-name> \
    --pages /tmp/opencode/probe-fixture.png /tmp/opencode/fixture-page-1.png /tmp/opencode/fixture-page-2.png
```

`--pages` takes any images. The three used here are synthetic (`fixture.ly`,
engraved with LilyPond and rendered at 300 dpi) plus the fixture from the earlier
probe — no scanned or copyrighted music.

**The dataset is flat, deliberately.** `kaggle datasets create` defaults to
`--dir-mode skip`, which silently ignores every subdirectory; `--dir-mode zip|tar`
archives each one, so the kernel would see `homr-models.tar` instead of a tree.
Loose files sidestep both, and the notebook restores homr's directory structure by
filename prefix (`segnet*` → `segmentation/`, `encoder*`/`decoder*` →
`transformer/`). `build_bundle.py` warns if the staging dir contains any
subdirectory.

## Push

One-time authentication, needs a browser:

```bash
kaggle auth login
```

Then, with `__USERNAME__` replaced by the account the login reported:

```bash
kaggle datasets create -p ~/kaggle/scorehalo-gpu/dataset      # private by default
kaggle kernels push  -p ~/kaggle/scorehalo-gpu/kernel         # --accelerator NvidiaTeslaT4
kaggle kernels output <user>/scorehalo-gpu-smoke -p ~/kaggle/scorehalo-gpu/results
kaggle quota                                                  # GPU hours left this week
```

`datasets version` after the first push:

```bash
kaggle datasets version -p ~/kaggle/scorehalo-gpu/dataset -m "what changed"
```

## What the notebook measures

Not "did it run" — that is a weak claim. It checks two independent signals that
the GPU actually did the work:

- `onnxruntime.get_available_providers()` contains `CUDAExecutionProvider`; and
- homr did **not** print its fallback warning. homr silently drops to the CPU
  when the session falls back, and `decoder_inference.py` logs
  *"Onnxruntime is not using GPU and therefore falling back to CPU. This is
  slow."* ScoreHalo captures the engine's stderr into the manifest, so the
  notebook can grep for it.

It then compares wall time per page against the measured CPU baseline of ~58 s
per 300-dpi page on this machine.

## Known limits, stated plainly

- **oemer cannot use a Kaggle GPU.** `oemer/inference.py` hardcodes
  `providers = ["CPUExecutionProvider"]` (CoreML excepted). A T4 buys oemer
  nothing until that line is patched — and it is third-party MIT code, so the
  patch would have to be maintained. Only homr benefits today.
- **These pages are generated**, so the run measures speed, not accuracy. No
  automated check in ScoreHalo compares a transcription against a scan.
- **Kaggle free tier** is roughly 30 GPU-hours per week; a 12-hour cap per
  session. A long book run can be killed mid-way, which is what the
  manifest-based resume is for.
- **`--render` / `--pdf` are off** in the notebook: Verovio and cairosvg are not
  in the Kaggle image, and installing them costs more than the run saves.

## Licence note

The bundle mixes licences: ScoreHalo is MIT, the homr ONNX weights are
**AGPL-3.0** (same as homr itself, redistributed unmodified), the pages are CC0.
ScoreHalo never imports homr — it drives the CLI as a subprocess, which is how
an MIT project keeps an AGPL dependency at arm's length. Keep the dataset
private unless that mixture is what you mean to publish.
