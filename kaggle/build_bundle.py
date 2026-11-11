#!/usr/bin/env python3
"""Assemble the Kaggle upload bundle for ScoreHalo.

Produces a directory that can be pushed with `kaggle datasets create -p DIR`
(dataset) plus a sibling kernel folder that can be pushed with
`kaggle kernels push -p DIR`.

Nothing here is downloaded: the ONNX weights are copied out of an already
installed homr, so the bundle is byte-identical to what runs locally. That is
deliberate — the earlier Kaggle probe died on DNS, and a bundle that needs the
network is a bundle that can fail for reasons unrelated to the code.

Usage:
    python3 kaggle/build_bundle.py --out ~/kaggle/scorehalo-gpu \\
        --pages /path/to/three/pages [--homr-pkg /path/to/site-packages/homr]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATASET_ID = "__USERNAME__/scorehalo-gpu-bundle"
KERNEL_ID = "__USERNAME__/scorehalo-gpu-smoke"

DATASET_METADATA = {
    "title": "ScoreHalo GPU bundle",
    "id": DATASET_ID,
    "licenses": [{"name": "other"}],
    "subtitle": "Wheels, homr fp32+fp16 ONNX weights and synthetic 300-dpi pages",
    "description": (
        "Self-contained inputs for running the ScoreHalo OMR pipeline on a Kaggle "
        "GPU without any network access.\n\n"
        "wheels/      ScoreHalo (MIT) as a built wheel.\n"
        "homr-models/ ONNX weights for homr 0.7.0, both fp32 (CPU) and fp16 (CUDA). "
        "These are redistributed unmodified from homr by Christian Liebhardt, "
        "licensed AGPL-3.0 -- see https://github.com/liebharc/homr. The fp16 set is "
        "what homr actually loads on a CUDA execution provider; without it the GPU "
        "path cannot start.\n"
        "pages/       Three synthetic 300-dpi pages generated from a LilyPond file "
        "written for this purpose. No scanned or copyrighted music, no personal data.\n\n"
        "Licences are mixed: ScoreHalo is MIT, the homr weights are AGPL-3.0, and the "
        "pages are CC0. Keep this dataset private unless that mixture is what you "
        "intend to publish."
    ),
}

KERNEL_METADATA = {
    "id": KERNEL_ID,
    "title": "ScoreHalo GPU smoke test",
    "code_file": "notebook.ipynb",
    "language": "python",
    "kernel_type": "notebook",
    "is_private": True,
    "enable_gpu": True,
    "enable_internet": True,
    "dataset_sources": [DATASET_ID],
    "kernel_sources": [],
    "competition_sources": [],
    "model_sources": [],
}

PAGES_README = """\
# pages/

300-dpi page images. All synthetic — nothing here is a scan of published music.

| file | origin |
|---|---|
{table}

`kaggle/fixture.ly` is plain C major on a piano grand staff written for this
test, engraved with LilyPond 2.24.3, rendered to PDF and then rasterised at
300 dpi with pypdfium2. A wrong clef or a wrong octave shows up immediately in
the emitted MusicXML. The probe fixture is the degraded photocopy-style page
from the earlier Kaggle run, kept because it is already known to survive a
Kaggle round trip.

These pages measure **speed**, not accuracy. There is no ground-truth
transcription to compare against, and no automated check in ScoreHalo compares a
transcription to a scan.
"""

DATASET_README = """\
# ScoreHalo GPU bundle

Inputs for `scorehalo-gpu-smoke`. Nothing is downloaded at run time.

```
wheels/scorehalo-0.0.1-py3-none-any.whl   ScoreHalo, MIT
homr-models/segmentation/*.onnx           homr segnet, fp32 + fp16
homr-models/transformer/*.onnx            homr encoder/decoder, fp32 + fp16
pages/page-000[1-3].png                   synthetic 300-dpi pages (CC0)
```

## Licence of the weights

The ONNX files in `homr-models/` are redistributed **unmodified** from
[homr](https://github.com/liebharc/homr) by Christian Liebhardt, which is
licensed **AGPL-3.0** — the weights carry the same licence as the code. Source
for the exact versions is the homr repository; the filenames embed the release
hashes (`segnet_308`, `..._465`, `..._396`).

They are here so that a Kaggle kernel with the network disabled can still run
homr. ScoreHalo itself never imports homr — it drives the CLI as a subprocess,
which is how an MIT project keeps an AGPL dependency at arm's length.

## Why both fp32 and fp16

homr's CUDA path loads `*_fp16.onnx` and its CPU path loads the fp32 files. Ship
only the fp32 set and a GPU run will fail to start the session; ship only fp16
and a CPU run gets the slower model. Both are ~75 MB in total, which is cheap
insurance against a confusing failure.
"""


def build_wheel(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(dest)],
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    wheels = sorted(dest.glob("scorehalo-*.whl"))
    if not wheels:
        raise SystemExit("pip wheel produced no wheel")
    return wheels[-1]


def find_homr_pkg(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_dir():
            raise SystemExit(f"--homr-pkg {p} is not a directory")
        return p
    # Prefer the interpreter this script runs under, then the project venv.
    for cand in (
        Path(sys.executable).parent.parent / "lib",
        REPO / ".venv" / "lib",
    ):
        for p in glob.glob(str(cand / "python*" / "site-packages" / "homr")):
            return Path(p)
    raise SystemExit("could not locate an installed homr; pass --homr-pkg")


def copy_models(homr_pkg: Path, dest: Path) -> list[str]:
    copied = []
    for sub in ("segmentation", "transformer"):
        src_dir = homr_pkg / sub
        if not src_dir.is_dir():
            raise SystemExit(f"missing {src_dir}")
        dst_dir = dest / "homr-models" / sub
        dst_dir.mkdir(parents=True, exist_ok=True)
        onnx = sorted(src_dir.glob("*.onnx"))
        if not onnx:
            raise SystemExit(f"no .onnx in {src_dir}")
        for f in onnx:
            shutil.copy2(f, dst_dir / f.name)
            copied.append(f"{sub}/{f.name}")
    return copied


def copy_pages(pages: list[str], dest: Path) -> list[dict[str, str]]:
    """Copy pages in the order given and report what each one actually was.

    The order is preserved rather than sorted: the caller passes the probe
    fixture first on purpose, and an alphabetical sort would silently rename
    which page is which.
    """
    dst = dest / "pages"
    dst.mkdir(parents=True, exist_ok=True)
    if not pages:
        raise SystemExit("no pages given; pass --pages a.png b.png c.png")
    out = []
    for i, p in enumerate(pages, start=1):
        src = Path(p).expanduser()
        if not src.is_file():
            raise SystemExit(f"page not found: {src}")
        name = f"page-{i:04d}{src.suffix.lower()}"
        shutil.copy2(src, dst / name)
        out.append({"name": name, "origin": src.name, "bytes": str(src.stat().st_size)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="~/kaggle/scorehalo-gpu")
    ap.add_argument("--pages", nargs="+", required=True)
    ap.add_argument("--homr-pkg", default=None)
    ap.add_argument(
        "--username",
        default=None,
        help="Kaggle account name; substitutes __USERNAME__ in both metadata files. "
        "Find it after `kaggle auth login` in ~/.config/kaggle/kaggle.json.",
    )
    args = ap.parse_args()

    dataset_meta = dict(DATASET_METADATA)
    kernel_meta = dict(KERNEL_METADATA)
    if args.username:
        dataset_meta["id"] = dataset_meta["id"].replace("__USERNAME__", args.username)
        kernel_meta["id"] = kernel_meta["id"].replace("__USERNAME__", args.username)
        kernel_meta["dataset_sources"] = [
            s.replace("__USERNAME__", args.username) for s in kernel_meta["dataset_sources"]
        ]

    root = Path(args.out).expanduser()
    dataset = root / "dataset"
    kernel = root / "kernel"
    dataset.mkdir(parents=True, exist_ok=True)
    kernel.mkdir(parents=True, exist_ok=True)

    wheel = build_wheel(dataset / "wheels")
    homr_pkg = find_homr_pkg(args.homr_pkg)
    models = copy_models(homr_pkg, dataset)
    pages = copy_pages(args.pages, dataset)

    (dataset / "datasets-metadata.json").write_text(json.dumps(dataset_meta, indent=2) + "\n")
    (dataset / "README.md").write_text(DATASET_README)
    table = "\n".join(
        f"| `{p['name']}` | `{p['origin']}` ({int(p['bytes']) / 1e6:.2f} MB) |" for p in pages
    )
    (dataset / "pages" / "README.md").write_text(PAGES_README.replace("{table}", table))
    (kernel / "kernel-metadata.json").write_text(json.dumps(kernel_meta, indent=2) + "\n")
    shutil.copy2(REPO / "kaggle" / "notebook.ipynb", kernel / "notebook.ipynb")
    shutil.copy2(REPO / "kaggle" / "README.md", root / "README.md")

    fp16 = [m for m in models if "fp16" in m]
    total = sum(f.stat().st_size for f in dataset.rglob("*") if f.is_file())
    print(f"bundle root : {root}")
    print(f"wheel       : {wheel.name}")
    print(f"homr models : {len(models)} files ({len(fp16)} fp16)")
    print(f"pages       : {', '.join(p['name'] for p in pages)}")
    print(f"dataset size: {total / 1e6:.1f} MB")
    if len(fp16) < 3:
        print("WARNING: fewer than 3 fp16 weights — a GPU run cannot start.")
        print("         Fetch them with: python -c \"from homr.main import download_weights;"
              " download_weights(True, True, False)\"")


if __name__ == "__main__":
    main()
