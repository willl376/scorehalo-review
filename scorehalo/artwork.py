"""Preserve the artwork that ``restore.py`` paints out.

The restore detector returns boxes in *source scan pixels*.  This module crops
those boxes from the ORIGINAL page and records a SHA-256 for each crop so a
reviewer can see exactly what was hidden from the recognition engine.

Deliberately NOT implemented: re-compositing crops onto engraved output.  The
engraver repaginates, so a source-pixel box has no coordinate mapping onto a
rendered page.  Crops belong beside the evidence in the review UI, not painted
onto a different layout.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image


def save_crops(
    source: Path,
    regions: list[dict],
    dest: Path,
    *,
    prefix: str = "artwork",
) -> list[dict]:
    """Write one PNG per detected region; return provenance entries.

    Entries use absolute ``path`` strings; callers convert to work-relative
    paths before putting them in a manifest.  Boxes are clamped to the image.
    """
    source = Path(source)
    dest = Path(dest)
    if not regions:
        return []
    dest.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as im:
        image = im.convert("RGB")
    iw, ih = image.size
    entries: list[dict] = []
    for n, region in enumerate(regions, 1):
        x = max(0, int(region.get("x", 0)))
        y = max(0, int(region.get("y", 0)))
        x2 = min(iw, x + max(0, int(region.get("width", 0))))
        y2 = min(ih, y + max(0, int(region.get("height", 0))))
        if x2 <= x or y2 <= y:
            continue
        box = image.crop((x, y, x2, y2))
        out = dest / f"{prefix}-{n:02d}.png"
        box.save(out, format="PNG")
        entries.append(
            {
                "path": str(out.resolve()),
                "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
                "box": {**region, "x": x, "y": y, "width": x2 - x, "height": y2 - y},
                "width": x2 - x,
                "height": y2 - y,
            }
        )
    return entries
