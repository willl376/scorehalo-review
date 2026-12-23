"""Page ingestion: turn any supported input into a list of raster page images.

The recognition engines want *images*, but the common case for scanned songbooks
is a multi-page **PDF**.  So ingestion is the front door of the pipeline: a PDF
(or a plain image) is rasterized into one PNG per page at a chosen DPI, giving
the rest of ScoreHalo a single, uniform page model.

pypdfium2 (Apache/BSD, permissive) does the rasterizing; Pillow normalizes plain
images.  Both are imported lazily so importing this module never requires them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_PDF_SUFFIXES = {".pdf"}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"}


class IngestError(RuntimeError):
    """Raised when an input cannot be turned into page images."""


@dataclass(frozen=True)
class IngestedPage:
    """One rasterized page on disk, in document order."""

    index: int  # 1-based, across the whole ingestion run
    image: str  # path to the PNG page image
    source: str  # the original document it came from
    source_page: int  # 1-based page number within that document
    dpi: int

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "image": self.image,
            "source": self.source,
            "source_page": self.source_page,
            "dpi": self.dpi,
        }


def _require_pypdfium2():
    try:
        import pypdfium2 as pdfium
    except Exception as exc:  # pragma: no cover - exercised only without the dep
        raise IngestError(
            "PDF input needs pypdfium2 (pip install pypdfium2)"
        ) from exc
    return pdfium


def _require_pillow():
    try:
        from PIL import Image
    except Exception as exc:  # pragma: no cover
        raise IngestError("image input needs Pillow (pip install pillow)") from exc
    return Image


def count_pages(path: str | Path) -> int:
    """Number of pages in a PDF, or 1 for a single image."""
    source = Path(path)
    if not source.is_file():
        raise IngestError(f"input not found: {source}")
    suffix = source.suffix.lower()
    if suffix in _IMAGE_SUFFIXES:
        return 1
    if suffix not in _PDF_SUFFIXES:
        raise IngestError(f"unsupported input type: {source.suffix or '(none)'}")
    pdfium = _require_pypdfium2()
    with pdfium.PdfDocument(str(source)) as pdf:
        return len(pdf)


def _select(page_no: int, pages: set[int] | None) -> bool:
    return pages is None or page_no in pages


def _rasterize_pdf(
    source: Path,
    outdir: Path,
    *,
    dpi: int,
    pages: set[int] | None,
    start: int,
    page_dpi: dict[int, int] | None = None,
) -> list[IngestedPage]:
    pdfium = _require_pypdfium2()
    produced: list[IngestedPage] = []
    with pdfium.PdfDocument(str(source)) as pdf:
        total = len(pdf)
        for page_no in range(1, total + 1):
            if not _select(page_no, pages):
                continue
            use_dpi = (page_dpi or {}).get(page_no, dpi)
            bitmap = pdf[page_no - 1].render(scale=use_dpi / 72.0)
            image = bitmap.to_pil().convert("RGB")
            dest = outdir / f"page-{start + len(produced):04d}.png"
            image.save(dest, format="PNG")
            produced.append(
                IngestedPage(
                    index=start + len(produced),
                    image=str(dest),
                    source=str(source),
                    source_page=page_no,
                    dpi=use_dpi,
                )
            )
    return produced


def _rasterize_image(
    source: Path, outdir: Path, *, dpi: int, start: int
) -> list[IngestedPage]:
    Image = _require_pillow()
    dest = outdir / f"page-{start:04d}.png"
    try:
        from PIL import ImageOps

        with Image.open(source) as img:
            if getattr(img, "n_frames", 1) > 1:
                raise IngestError("Multipage images must be split into single-page images before ingestion")
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or "transparency" in img.info:
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                flat.save(dest, format="PNG")
            else:
                img.convert("RGB").save(dest, format="PNG")
    except IngestError:
        raise
    except (OSError, ValueError) as exc:
        raise IngestError(f"cannot read image {source}: {exc}") from exc
    return [
        IngestedPage(
            index=start,
            image=str(dest),
            source=str(source),
            source_page=1,
            dpi=dpi,
        )
    ]


def ingest(
    sources: str | Path | list[str | Path],
    outdir: str | Path,
    *,
    dpi: int = 300,
    pages: set[int] | None = None,
    auto_scale: float | None = None,
) -> list[IngestedPage]:
    """Rasterize ``sources`` into ``outdir`` as ``page-NNNN.png`` files.

    ``sources`` may be a single path or a list, mixing PDFs and images.  ``pages``
    optionally restricts which 1-based PDF page numbers are kept (useful to skip
    covers); it does not apply to plain images.
    """
    if dpi <= 0:
        raise IngestError("dpi must be positive")
    if auto_scale is not None and not 0 < auto_scale <= 2:
        raise IngestError("auto_scale must be between 0 and 2")
    if isinstance(sources, (str, Path)):
        sources = [sources]

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)

    produced: list[IngestedPage] = []
    for item in sources:
        source = Path(item)
        if not source.is_file():
            raise IngestError(f"input not found: {source}")
        suffix = source.suffix.lower()
        start = len(produced) + 1
        if suffix in _PDF_SUFFIXES:
            try:
                page_dpi = _auto_page_dpi(source, auto_scale) if auto_scale else None
                produced.extend(
                    _rasterize_pdf(
                        source, out, dpi=dpi, pages=pages, start=start, page_dpi=page_dpi
                    )
                )
            except IngestError:
                raise
            except Exception as exc:  # noqa: BLE001 - pdfium error types vary by version
                raise IngestError(f"cannot read PDF {source}: {exc}") from exc
        elif suffix in _IMAGE_SUFFIXES:
            produced.extend(_rasterize_image(source, out, dpi=dpi, start=start))
        else:
            raise IngestError(f"unsupported input type: {source.suffix or '(none)'}")

    if not produced:
        raise IngestError("no pages were produced (empty selection or empty documents)")
    return produced


def page_image_ppi(path: str | Path) -> dict[int, float | None]:
    """Effective ppi of the largest embedded image on each PDF page.

    Read-only. Returns {page_number: ppi}; None where a page has no embedded
    raster image (e.g. a vector PDF). Computed from pixels / placed inches, so
    it does not trust a scanner's declared dpi.
    """
    source = Path(path)
    if source.suffix.lower() not in _PDF_SUFFIXES:
        raise IngestError("page_image_ppi needs a PDF")
    pdfium = _require_pypdfium2()
    from pypdfium2 import raw

    result: dict[int, float | None] = {}
    with pdfium.PdfDocument(str(source)) as pdf:
        for number in range(1, len(pdf) + 1):
            best = None
            for obj in pdf[number - 1].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
                left, bottom, right, top = obj.get_bounds()
                width_px, height_px = obj.get_px_size()
                inches = (right - left) / 72.0
                if inches <= 0 or width_px <= 0:
                    continue
                if best is None or width_px * height_px > best[0]:
                    best = (width_px * height_px, width_px / inches)
            result[number] = round(best[1]) if best else None
    return result


def _auto_page_dpi(source: Path, scale: float) -> dict[int, int]:
    """Per-page render dpi = native scan ppi * scale (clamped 100-600).

    Pages with no embedded raster (vector pages) are left out so they keep
    the caller's ``dpi``.
    """
    out: dict[int, int] = {}
    for number, ppi in page_image_ppi(source).items():
        if ppi:
            out[number] = int(min(600, max(100, round(ppi * scale))))
    return out
