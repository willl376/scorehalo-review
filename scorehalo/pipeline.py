"""End-to-end pipeline: one document in, a recognized reviewable score out.

This is the orchestration layer that ties the pieces together::

    ingest (PDF -> pages) -> recognize (per page) -> join -> export -> manifest

It writes everything into a single predictable :class:`~scorehalo.workdir.WorkDir`
and produces a top-level ``manifest.json`` shaped for the review UI
(:mod:`scorehalo.serve`), so a whole scorebook can be run and proofread with one
command.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import export
from .backends import BackendError, get_backend
from .batch import PageOutcome, join_outcomes, recognize_pages
from .ingest import IngestedPage, ingest
from .storage import atomic_json, atomic_text
from .verification import summary as verification_summary, verify_musicxml
from .workdir import WorkDir


@dataclass
class RunResult:
    """Summary of a pipeline run."""

    work: WorkDir
    page_count: int
    ok_count: int
    joined: str | None = None
    exports: dict[str, str] = field(default_factory=dict)
    manifest: str | None = None

    @property
    def root(self) -> Path:
        return self.work.root


def _build_manifest(
    work: WorkDir,
    *,
    engine: str,
    dpi: int,
    pages: list[IngestedPage],
    outcomes: list[PageOutcome],
    meta: dict[int, dict],
    joined: str | None,
    exports: dict[str, str],
) -> dict:
    by_index = {o.index: o for o in outcomes}
    page_entries = []
    for ingested in pages:
        info = meta.get(ingested.index, {})
        outcome = by_index.get(ingested.index)
        skipped = not info.get("keep", True)
        page_entries.append(
            {
                "index": ingested.index,
                "source": ingested.source,
                "source_page": ingested.source_page,
                "image": work.relative(info.get("image") or ingested.image),
                "original_image": work.relative(ingested.image),
                "warnings": outcome.warnings if outcome else [],
                "engine_logs": {
                    stream: work.relative(path)
                    for stream, path in outcome.engine_logs.items()
                } if outcome else {},
                "verification": verification_summary(outcome.verification) if outcome else {},
                "musicxml_path": work.relative(outcome.musicxml_path) if outcome else None,
                "ok": bool(outcome.ok) if outcome else False,
                "measures": outcome.measures if outcome else 0,
                "notes": outcome.notes if outcome else 0,
                "problems": outcome.problems if outcome else [],
                "error": outcome.error if outcome else None,
                "skipped": skipped,
                "skip_reason": info.get("skip_reason") if skipped else None,
                "quality_warnings": info.get("quality_warnings", []),
                "triage": info.get("triage"),
                "restore": info.get("restore"),
                "decision": "skipped" if skipped else None,
            }
        )
    return {
        "engine": engine,
        "dpi": dpi,
        "page_count": len(pages),
        "ok_count": sum(1 for o in outcomes if o.ok),
        "failed_count": sum(1 for o in outcomes if o.error),
        "invalid_count": sum(1 for o in outcomes if not o.ok and not o.error),
        "recognition_complete": bool(outcomes) and all(o.ok for o in outcomes),
        "source_review": "not_performed",
        "skipped_count": sum(1 for e in page_entries if e["skipped"]),
        "joined": work.relative(joined),
        "exports": {fmt: work.relative(path) for fmt, path in exports.items()},
        "pages": page_entries,
    }


def run_pipeline(
    sources,
    work_root: str | Path,
    *,
    engine: str = "stub",
    dpi: int = 300,
    page_numbers: set[int] | None = None,
    render_svg: bool = False,
    make_pdf: bool = False,
    join: bool = True,
    options: dict | None = None,
    triage: bool = True,
    skip_text: bool = False,
    mask_graphics: bool = False,
    enhance: bool = False,
    fill_specks: bool = False,
    drop_lyric_text: bool = False,
    log=print,
) -> RunResult:
    """Run the full pipeline over ``sources`` (PDF/image paths) into ``work_root``.

    ``triage`` gates clearly non-music pages (blank/colour cover) before spending
    CPU; ``skip_text`` additionally drops pages with no staff-like lines.
    ``mask_graphics``/``enhance``/``fill_specks`` restore each kept page before
    recognition. Speck fill is calibrated for ~300 DPI and is opt-in.
    """
    backend = get_backend(engine)
    if not backend.is_available():
        raise BackendError(f"backend {engine!r} is not available on this machine")
    work = WorkDir.create(work_root)
    work.log(f"run: engine={engine} dpi={dpi} sources={sources}")

    # 1. ingest
    log(f"ingesting ({dpi} dpi) ...")
    pages = ingest(sources, work.pages_dir, dpi=dpi, pages=page_numbers)
    log(f"  {len(pages)} page(s) ingested")
    work.log(f"ingested {len(pages)} page(s)")

    # 2. triage + optional restore
    from . import restore as restore_mod
    from . import triage as triage_mod

    options = options or {}
    enhance_kwargs = options.get("enhance") if isinstance(options.get("enhance"), dict) else None

    meta: dict[int, dict] = {}
    labels: dict[int, str] = {}
    recognize_indices: list[int] = []
    recognize_images: list[str] = []
    for page in pages:
        info: dict = {"image": page.image}
        keep = True
        if triage:
            stats = triage_mod.analyze(triage_mod.load_rgb(page.image))
            info["triage"] = stats.to_dict()
            labels[page.index] = stats.label
            keep, why = triage_mod.should_recognize(stats, skip_text=skip_text)
            info["keep"] = keep
            info["skip_reason"] = None if keep else why
            warn = []
            if dpi < 200:
                warn.append(f"dpi {dpi}<200")
            if stats.interline_px is not None and stats.interline_px < 6:
                warn.append(f"interline {stats.interline_px:.1f}px small")
            if stats.label == "music" and stats.staff_rows < 5:
                warn.append(f"only {stats.staff_rows} staff rows")
            suffix = f" WARN[{', '.join(warn)}]" if warn else ""
            log(f"  page {page.index:>3}: {stats.label:<6} {'keep' if keep else 'skip'} ({why}){suffix}")
            if warn:
                info["quality_warnings"] = warn
        if not keep:
            meta[page.index] = info
            continue
        if mask_graphics or enhance or fill_specks:
            restored, report = restore_mod.restore_page(
                triage_mod.load_rgb(page.image),
                mask=mask_graphics,
                enhance_contrast=enhance,
                fill_specks=fill_specks,
                enhance_kwargs=enhance_kwargs,
                speck_kwargs={"dpi": dpi},
            )
            nregions = len(report.get("regions", []))
            specks = report.get("specks") or {}
            speck_n = int(specks.get("components", 0))
            if nregions or report.get("enhanced") or speck_n or specks.get("skipped"):
                dest = work.pages_dir / f"page-{page.index:04d}.restored.png"
                from PIL import Image

                Image.fromarray(restored).save(dest)
                info["restore"] = report
                info["image"] = str(dest)
                if nregions:
                    # Keep the original artwork as cropped review evidence.
                    from . import artwork

                    crops = artwork.save_crops(
                        page.image,
                        report["regions"],
                        work.pages_dir / "artwork" / f"page-{page.index:04d}",
                    )
                    info["restore"]["crops"] = [
                        {**crop, "path": work.relative(Path(crop["path"]))} for crop in crops
                    ]
                log(
                    f"  page {page.index:>3}: restored ({nregions} region(s), "
                    f"enhance={report.get('enhanced')}, specks={speck_n})"
                )
        meta[page.index] = info
        recognize_indices.append(page.index)
        recognize_images.append(info["image"])

    # 3. recognize
    if recognize_images:
        log(f"recognizing {len(recognize_images)} page(s) with {engine!r} ...")
        outcomes = recognize_pages(
            backend, recognize_images, str(work.out_dir), dpi=dpi,
            options=options, indices=recognize_indices,
        )
    else:
        outcomes = []
    from pathlib import Path as _P
    from .batch import page_report, repair_odd_pages
    outcomes, repair_notes = repair_odd_pages(
        outcomes, engine, str(work.out_dir), dpi=dpi, options=options,
        raw_dir=str(_P(str(work.out_dir)).parent / "pages"), log=log,
    )
    for outcome in outcomes:
        if outcome.ok:
            detail = f"{outcome.measures} measures, {outcome.notes} notes"
        elif outcome.error:
            detail = outcome.error
        else:
            detail = "; ".join(outcome.problems)
        log(f"  page {outcome.index:>3}: {'ok' if outcome.ok else 'bad':<3} {detail}")
        work.log(f"page {outcome.index}: ok={outcome.ok} {detail}")
    for line in page_report(outcomes, repair_notes, engine, labels):
        log(line)

    # 4. join
    join_error = None
    export_errors = {}
    joined_xml = None
    joined_path = None
    lyric_dropped = 0
    if join:
        candidate = work.score_musicxml
        try:
            joined_xml = join_outcomes(outcomes, str(candidate), new_page=True)
        except ValueError as exc:
            log(f"warning: join blocked: {exc}")
            join_error = str(exc)
        if joined_xml is None:
            log("warning: no valid pages to join")
            retired = work.retire_stale_outputs()
            if retired:
                log(f"renamed stale outputs from an earlier run: {', '.join(retired)}")
        else:
            joined_path = str(candidate)
            if drop_lyric_text:
                from .lyric_text import strip_lyric_text

                joined_xml, lyric_dropped = strip_lyric_text(joined_xml)
                if lyric_dropped:
                    atomic_text(joined_path, joined_xml)
                log(f"dropped {lyric_dropped} lyric-like text direction(s)")

    # 5. exports
    exports: dict[str, str] = {}
    if joined_path is not None:
        exports["musicxml"] = joined_path
        try:
            exports["mxl"] = export.write_mxl(joined_xml, work.score_mxl)
        except export.ExportError as exc:  # pragma: no cover
            export_errors["mxl"] = str(exc)
            log(f"warning: mxl export skipped: {exc}")
        if render_svg:
            try:
                export.write_svgs(joined_xml, work.svg_dir)
                exports["svg"] = str(work.svg_dir)
                log(f"rendered SVG -> {work.relative(work.svg_dir)}")
            except export.ExportError as exc:
                export_errors["svg"] = str(exc)
                log(f"warning: SVG render skipped: {exc}")
        if make_pdf:
            try:
                exports["pdf"] = export.write_pdf(joined_xml, work.root / "score.pdf")
                log("wrote PDF score.pdf")
            except export.ExportError as exc:
                export_errors["pdf"] = str(exc)
                log(f"warning: PDF export skipped: {exc}")

    # 6. manifest
    manifest = _build_manifest(
        work, engine=engine, dpi=dpi, pages=pages, outcomes=outcomes,
        meta=meta, joined=joined_path, exports=exports,
    )
    manifest["join_error"] = join_error
    manifest["lyric_text_dropped"] = lyric_dropped
    manifest["export_errors"] = export_errors
    manifest["complete"] = bool(pages) and all(o.ok for o in outcomes) and len(outcomes) == len(pages) and not join_error
    report = {"source_review": "not_performed", "clef_audit": "enabled; XML declarations only, not image recognition", "join_error": join_error,
              "pages": [{"index": o.index, **o.verification} for o in outcomes],
              "joined": verify_musicxml(joined_xml) if joined_xml else None}
    report_path = work.root / "verification.json"
    atomic_json(report_path, report)
    manifest["needs_review"] = any(f.get("code") == "part_length_mismatch" for f in ((report["joined"] or {}).get("findings") or []))
    manifest["verification_report"] = work.relative(report_path)
    manifest_path = work.write_manifest(manifest)
    work.log(
        f"manifest: {len(pages)} pages, {manifest['ok_count']} ok, "
        f"{manifest['skipped_count']} skipped"
    )

    return RunResult(
        work=work,
        page_count=len(pages),
        ok_count=manifest["ok_count"],
        joined=joined_path,
        exports=exports,
        manifest=manifest_path,
    )
