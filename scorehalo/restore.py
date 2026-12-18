"""Page restoration: mask out photos/graphics so the music survives.

This is the differentiator.  Classic OMR (Audiveris) tries to *decompose* a page
and gives up when it meets a photograph or illustration.  ScoreHalo instead
*restores* the page first: detect large non-music regions (colour blocks, solid
photographs) and paint them out, leaving the staff notation untouched, so the
recognition engine only ever sees music.

The detector is deliberately conservative so it is a no-op on an ordinary
grayscale music scan:

* **colour** pixels (high HSV saturation) are graphic/photo material;
* **solid ink blobs** survive a heavy morphological opening -- thin music strokes
  (staff lines, stems, noteheads) do not.

Regions below ``min_area_frac`` of the page are ignored.  OpenCV is required and
imported lazily (it is an optional dependency).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


class RestoreError(RuntimeError):
    """Raised when a page cannot be restored (e.g. OpenCV missing)."""


@dataclass
class GraphicRegion:
    """A detected non-music region (bounding box, in output-page pixels)."""

    x: int
    y: int
    width: int
    height: int
    area: int
    kind: str  # "color" or "solid"

    def to_dict(self) -> dict:
        return {
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "area": self.area,
            "area_units": "detection_pixels",
            "kind": self.kind,
        }


def available() -> bool:
    """Whether the restoration stack (OpenCV) is importable."""
    try:
        import cv2  # noqa: F401

        return True
    except Exception:  # pragma: no cover - depends on the environment
        return False


def _require_cv2():
    try:
        import cv2

        return cv2
    except Exception as exc:  # pragma: no cover - depends on the environment
        raise RestoreError(
            "page restoration needs OpenCV (pip install opencv-python-headless)"
        ) from exc


def detect_graphics(
    image: np.ndarray,
    *,
    max_dim: int = 1500,
    solid_frac: float = 0.02,
    sat_thresh: int = 60,
    min_area_frac: float = 0.02,
) -> tuple[np.ndarray, list[GraphicRegion]]:
    """Return a boolean mask (full image size) of non-music pixels + regions.

    ``solid_frac`` sets the opening kernel as a fraction of the (downscaled)
    page height: ink that survives it is a solid block, not a thin stroke.
    ``min_area_frac`` drops small specks.
    """
    cv2 = _require_cv2()
    h, w = image.shape[:2]
    scale = min(1.0, max_dim / max(h, w))
    if scale < 1.0:
        small = cv2.resize(
            image, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA
        )
    else:
        small = image
    sh, sw = small.shape[:2]

    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    sat_mask = hsv[..., 1] > sat_thresh

    dark = (gray < 128).astype(np.uint8)
    k = max(3, int(round(sh * solid_frac)))
    if k % 2 == 0:
        k += 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    solid = cv2.morphologyEx(dark, cv2.MORPH_OPEN, kernel)
    solid = cv2.dilate(solid, kernel, iterations=1)

    raw = (sat_mask | (solid > 0)).astype(np.uint8)
    raw = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(raw, connectivity=8)
    min_area = max(1, int(min_area_frac * sh * sw))
    keep = np.zeros_like(raw)
    regions: list[GraphicRegion] = []
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < min_area:
            continue
        x = int(stats[i, cv2.CC_STAT_LEFT])
        y = int(stats[i, cv2.CC_STAT_TOP])
        rw = int(stats[i, cv2.CC_STAT_WIDTH])
        rh = int(stats[i, cv2.CC_STAT_HEIGHT])
        component = labels == i
        kind = "color" if sat_mask[component].mean() > 0.5 else "solid"
        keep[component] = 1
        regions.append(GraphicRegion(x, y, rw, rh, area, kind))

    if scale < 1.0:
        full = cv2.resize(keep, (w, h), interpolation=cv2.INTER_NEAREST)
        # scale region boxes back to full resolution
        inv = 1.0 / scale
        regions = [
            GraphicRegion(
                int(r.x * inv), int(r.y * inv), int(r.width * inv), int(r.height * inv), r.area, r.kind
            )
            for r in regions
        ]
    else:
        full = keep
    return full.astype(bool), regions


def mask_graphics(image: np.ndarray, **kwargs) -> tuple[np.ndarray, list[GraphicRegion]]:
    """Return a copy of ``image`` with detected graphic regions painted white."""
    mask, regions = detect_graphics(image, **kwargs)
    if not mask.any():
        return image.copy(), regions
    out = image.copy()
    out[mask] = 255
    return out, regions


def enhance(image: np.ndarray, *, clip_limit: float = 2.0, tile: int = 8) -> np.ndarray:
    """Contrast-limit adaptive histogram equalization (CLAHE) for faint scans."""
    cv2 = _require_cv2()
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tile, tile))
    return cv2.cvtColor(clahe.apply(gray), cv2.COLOR_GRAY2RGB)


def fill_white_specks(
    image: np.ndarray,
    *,
    max_pixels: int = 2,
    max_dim: int = 2,
    threshold: int = 245,
    dark_threshold: int = 80,
    dpi: int | None = None,
) -> tuple[np.ndarray, dict]:
    """Fill tiny interior white pinholes in dark notation.

    Degraded scans can contain white specks inside staff lines/stems from paper or
    sensor noise. This conservatively fills only very small 8-connected white
    components that are not on the border and touch dark pixels. Legitimate
    interiors (notehead hollows, rests, counters) are usually larger or not
    surrounded the same way, but this is still opt-in.

    DPI caution: fixed pixel thresholds are calibrated for ~300 DPI scans. At
    higher DPI the same physical defect spans more pixels and fixed pixel limits
    become unreliable; above 350 DPI this returns the image unchanged with a
    warning in the report. Prefer normalizing to ~300 DPI before enabling.
    """
    report = {
        "components": 0,
        "pixels": 0,
        "max_pixels": max_pixels,
        "max_dim": max_dim,
        "threshold": threshold,
        "dark_threshold": dark_threshold,
        "dpi": dpi,
        "skipped": False,
        "skip_reason": None,
    }
    if dpi is not None and dpi > 350:
        report["skipped"] = True
        report["skip_reason"] = (
            f"dpi {dpi} > 350: white-speck fill is calibrated for ~300 DPI; "
            "resample to ~300 DPI before enabling to avoid overfilling notation"
        )
        return np.array(image, copy=True), report

    gray = np.asarray(image)
    if gray.ndim == 3:
        gray_u8 = (0.299 * gray[..., 0] + 0.587 * gray[..., 1] + 0.114 * gray[..., 2]).astype(np.uint8)
    else:
        gray_u8 = gray.astype(np.uint8)
    h, w = gray_u8.shape
    white_mask = (gray_u8 >= threshold).astype(np.uint8)
    dark_mask = gray_u8 <= dark_threshold

    try:
        import cv2
        nlabels, labels, stats, _ = cv2.connectedComponentsWithStats(
            white_mask, connectivity=8
        )
    except Exception:
        # Fallback: no cv2 - return unchanged rather than doing an expensive Python flood fill.
        report["skipped"] = True
        report["skip_reason"] = "cv2 unavailable for efficient connected-components"
        return np.array(image, copy=True), report

    # A white pixel touches notation when any pixel in its 3x3 neighbourhood is
    # dark. One dilation plus one histogram replaces the old per-component Python
    # loop: on a 2480x3509 page that loop rescanned the full label array for
    # every candidate and took over two minutes; this is ~0.5 s and produces
    # byte-identical output.
    touches = (
        cv2.dilate(dark_mask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        & white_mask.astype(bool)
    )
    touch_counts = np.bincount(labels[touches], minlength=nlabels)

    left = stats[:, cv2.CC_STAT_LEFT]
    top = stats[:, cv2.CC_STAT_TOP]
    width = stats[:, cv2.CC_STAT_WIDTH]
    height = stats[:, cv2.CC_STAT_HEIGHT]
    area = stats[:, cv2.CC_STAT_AREA]
    valid = (
        (area <= max_pixels)
        & ((width - 1) <= max_dim)
        & ((height - 1) <= max_dim)
        & (left > 0)
        & (top > 0)
        & ((left + width) < w)
        & ((top + height) < h)
        & (touch_counts > 0)
    )
    valid[0] = False  # background
    keep = np.nonzero(valid)[0]

    out = np.array(image, copy=True)
    if keep.size:
        out[np.isin(labels, keep)] = 0
    report["components"] = int(keep.size)
    report["pixels"] = int(area[keep].sum())
    return out, report


def restore_page(
    image: np.ndarray,
    *,
    mask: bool = True,
    enhance_contrast: bool = False,
    fill_specks: bool = False,
    enhance_kwargs: dict | None = None,
    speck_kwargs: dict | None = None,
    **kwargs,
) -> tuple[np.ndarray, dict]:
    """Mask graphics (colour-aware), optionally fill white specks, and/or enhance.

    Masking runs first so the colour-based detector still sees the original
    colour. White-speck fill runs before CLAHE so tiny pinholes are repaired on
    the scan pixels, then enhancement normalizes contrast. All restorative
    operations are opt-in.

    Returns the restored image and a small report dict for the manifest.
    """
    report: dict = {
        "regions": [],
        "enhanced": False,
        "specks_filled": False,
        "mask_requested": mask,
        "detector_options": {
            "max_dim": kwargs.get("max_dim", 1500),
            "solid_frac": kwargs.get("solid_frac", 0.02),
            "sat_thresh": kwargs.get("sat_thresh", 60),
            "min_area_frac": kwargs.get("min_area_frac", 0.02),
        },
    }
    out = image
    if mask:
        out, regions = mask_graphics(out, **kwargs)
        report["regions"] = [r.to_dict() for r in regions]
    if fill_specks:
        sk = speck_kwargs or {}
        out, speck_report = fill_white_specks(out, **sk)
        report["specks_filled"] = speck_report.get("components", 0) > 0
        report["specks"] = speck_report
    if enhance_contrast:
        ek = enhance_kwargs or {}
        out = enhance(out, **ek)
        report["enhanced"] = True
        report["enhance"] = {"clip_limit": ek.get("clip_limit", 2.0), "tile": ek.get("tile", 8)}
    return out, report
