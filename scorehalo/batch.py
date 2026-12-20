"""Batch recognition + page join.

Ties the single-page backend interface to a whole piece: recognize each page in
turn, save the per-page MusicXML, then join them into one score and write a
manifest describing what happened.
"""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .backends.base import RecognitionBackend, RecognizeRequest
from .join import join_musicxml
from .storage import atomic_json, atomic_text
from .validate import validate_musicxml
from .verification import verify_musicxml


def _counts(musicxml: str) -> tuple[int, int]:
    """Return (measures_in_first_part, notes_total)."""
    try:
        root = ET.fromstring(musicxml)
    except ET.ParseError:
        return (0, 0)

    def ln(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    parts = [c for c in root if ln(c.tag) == "part"]
    measures = sum(1 for c in parts[0] if ln(c.tag) == "measure") if parts else 0
    notes = sum(1 for p in parts for m in p for n in m if ln(n.tag) == "note")
    return (measures, notes)


@dataclass
class PageOutcome:
    index: int
    source: str
    musicxml_path: str | None = None
    ok: bool = False
    measures: int = 0
    notes: int = 0
    problems: list[str] = field(default_factory=list)
    error: str | None = None

    warnings: list[str] = field(default_factory=list)
    verification: dict = field(default_factory=dict)
    engine_logs: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "source": self.source,
            "musicxml_path": self.musicxml_path,
            "ok": self.ok,
            "measures": self.measures,
            "notes": self.notes,
            "problems": self.problems,
            "error": self.error,
            "warnings": self.warnings,
            "verification": self.verification,
            "engine_logs": self.engine_logs,
        }


def recognize_pages(
    backend: RecognitionBackend,
    sources: list[str],
    outdir: str,
    *,
    dpi: int = 300,
    options: dict | None = None,
    indices: list[int] | None = None,
) -> list[PageOutcome]:
    """Recognize each source page; write per-page MusicXML under ``outdir/pages``.

    ``indices`` optionally gives the page index to use for each source (defaults
    to 1-based enumeration), so callers that skip pages keep original numbering.
    """
    out = Path(outdir)
    pages_dir = out / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    if indices is None:
        indices = list(range(1, len(sources) + 1))

    if len(indices) != len(sources):
        raise ValueError("indices and sources must have equal length")
    if len(set(indices)) != len(indices) or any(i < 1 for i in indices):
        raise ValueError("page indices must be unique positive integers")
    outcomes: list[PageOutcome] = []
    for index, source in zip(indices, sources):
        src = Path(source)
        outcome = PageOutcome(index=index, source=str(src))
        page_options = dict(options or {})
        log_dir = out / "logs"
        if backend.name == "homr" and "log_dir" not in page_options:
            page_options["log_dir"] = str(log_dir)
        try:
            result = backend.recognize(
                RecognizeRequest(source=src, page=index, dpi=dpi, options=page_options)
            )
        except Exception as exc:  # noqa: BLE001 - report, don't abort the batch
            outcome.engine_logs = {
                stream: str(log_dir / f"page-{index:03d}.homr.{stream}.log")
                for stream in ("stdout", "stderr")
                if backend.name == "homr" and
                (log_dir / f"page-{index:03d}.homr.{stream}.log").is_file()
            }
            outcome.error = str(exc)
            outcomes.append(outcome)
            continue

        outcome.engine_logs = {
            stream: str(log_dir / f"page-{index:03d}.{backend.name}.{stream}.log")
            for stream in ("stdout", "stderr")
            if (
                backend.name == "homr"
                or backend.name == "audiveris"
                or backend.name == "oemer"
            )
            and (log_dir / f"page-{index:03d}.{backend.name}.{stream}.log").is_file()
        }
        xml_path = pages_dir / f"page-{index:03d}.musicxml"
        atomic_text(xml_path, result.musicxml)
        outcome.warnings = list(getattr(result, "warnings", []) or [])
        outcome.verification = verify_musicxml(result.musicxml)
        outcome.musicxml_path = str(xml_path)
        outcome.problems = validate_musicxml(result.musicxml)
        outcome.ok = not outcome.problems
        outcome.measures, outcome.notes = _counts(result.musicxml)
        outcomes.append(outcome)
    return outcomes


def join_outcomes(
    outcomes: list[PageOutcome], out_path: str, *, new_page: bool = True
) -> str | None:
    """Join the OK pages into one score, write it, and return it (or None)."""
    documents = [
        Path(o.musicxml_path).read_text(encoding="utf-8")
        for o in outcomes
        if o.ok and o.musicxml_path
    ]
    if not documents:
        return None
    joined = join_musicxml(documents, new_page=new_page)
    problems = validate_musicxml(joined)
    if problems:
        raise ValueError("Joined score failed structural checks: " + "; ".join(problems))
    atomic_text(out_path, joined)
    return joined


def write_manifest(
    outcomes: list[PageOutcome],
    outdir: str,
    *,
    backend: str,
    joined_path: str | None,
) -> str:
    """Write ``outdir/manifest.json`` summarising the batch; return its path."""
    manifest = {
        "backend": backend,
        "page_count": len(outcomes),
        "ok_count": sum(1 for o in outcomes if o.ok),
        "failed_count": sum(1 for o in outcomes if o.error),
        "invalid_count": sum(1 for o in outcomes if not o.ok and not o.error),
        "complete": bool(outcomes) and all(o.ok for o in outcomes),
        "source_review": "not_performed",
        "joined": joined_path,
        "pages": [o.to_dict() for o in outcomes],
    }
    path = Path(outdir) / "manifest.json"
    atomic_json(path, manifest)
    return str(path)


def _ln(tag):
    return tag.rsplit("}", 1)[-1]


def page_shape(musicxml):
    try:
        root = ET.fromstring(musicxml)
    except ET.ParseError:
        return (0, ())
    parts = [c for c in root if _ln(c.tag) == "part"]
    bars = tuple(sum(1 for m in prt if _ln(m.tag) == "measure") for prt in parts)
    return (len(parts), bars)


def _shape_of(outcome):
    if not outcome.musicxml_path:
        return None
    try:
        return page_shape(Path(outcome.musicxml_path).read_text(encoding="utf-8"))
    except OSError:
        return None


def _is_odd(shape, expected):
    if shape is None:
        return True
    nparts, bars = shape
    return nparts != expected or len(set(bars)) > 1


def _overfull_count(path):
    import xml.etree.ElementTree as ET
    from fractions import Fraction as F

    ln = lambda t: t.rsplit("}", 1)[-1]
    try:
        root = ET.parse(path).getroot()
        total = 0
        for part in [c for c in root if ln(c.tag) == "part"]:
            div, meter = None, F(4)
            for m in [c for c in part if ln(c.tag) == "measure"]:
                cur = top = F(0)
                for el in m:
                    t = ln(el.tag)
                    if t == "attributes":
                        for x in el:
                            if ln(x.tag) == "divisions":
                                div = F(x.text)
                            if ln(x.tag) == "time":
                                d = {ln(y.tag): y.text for y in x}
                                meter = F(d["beats"]) * 4 / F(d["beat-type"])
                    elif t in ("note", "backup", "forward") and div:
                        if t == "note":
                            kids = [ln(y.tag) for y in el]
                            if "grace" in kids or "chord" in kids:
                                continue
                        dur = el.find("duration")
                        if dur is None:
                            continue
                        d = F(dur.text) / div
                        cur = cur - d if t == "backup" else cur + d
                        top = max(top, cur)
                if top > meter:
                    total += 1
        return total
    except Exception:
        return None


def repair_odd_pages(outcomes, engine, outdir, *, dpi, options, raw_dir, log):
    from collections import Counter
    from .backends import get_backend

    shapes = {o.index: _shape_of(o) for o in outcomes}
    counts = Counter(s[0] for s in shapes.values() if s and s[0])
    notes = {}
    if len(outcomes) < 3 or not counts:
        return outcomes, notes
    expected = counts.most_common(1)[0][0]
    names = [engine] + [n for n in ("homr", "audiveris", "oemer") if n != engine]
    for pos, o in enumerate(outcomes):
        if not _is_odd(shapes[o.index], expected):
            continue
        log(f"  page {o.index:>3}: odd shape (expected {expected} parts), retrying")
        target = Path(outdir) / "pages" / f"page-{o.index:03d}.musicxml"
        raw = Path(raw_dir) / f"page-{o.index:04d}.png"
        sources = [o.source]
        if raw.is_file() and str(raw) != o.source:
            sources.append(str(raw))
        best = None
        for name in names:
            try:
                be = get_backend(name)
                if not be.is_available():
                    continue
            except Exception:
                continue
            for k, src in enumerate(sources):
                if name == engine and k == 0:
                    continue
                tmp = Path(outdir) / "retry" / f"p{o.index}-{name}-{k}"
                try:
                    new = recognize_pages(
                        be, [src], str(tmp), dpi=dpi, options=options,
                        indices=[o.index],
                    )[0]
                except Exception as exc:
                    log(f"    retry {name} on {Path(src).name} failed: {exc}")
                    continue
                shape = _shape_of(new)
                if not (new.musicxml_path and new.ok and not _is_odd(shape, expected)):
                    continue
                over = _overfull_count(new.musicxml_path)
                score = over if over is not None else 10**6
                log(f"    {name} on {Path(src).name}: normal shape, {score} overfull")
                if best is None or score < best[0]:
                    best = (score, name, src, new)
                if score == 0:
                    break
            if best is not None and best[0] == 0:
                break
        if best is None:
            notes[o.index] = "STILL ODD after retries: check this page by eye"
            log("    still odd after retries")
            continue
        score, name, src, new = best
        if target.is_file():
            shutil.copy2(target, str(target) + ".before-retry")
        atomic_text(target, Path(new.musicxml_path).read_text(encoding="utf-8"))
        new.musicxml_path = str(target)
        outcomes[pos] = new
        msg = f"retried with {name} on {Path(src).name}"
        if score:
            msg += f"; {score} overfull bar(s) remain: check by eye"
        notes[o.index] = msg
        log(f"    fixed with {name} on {Path(src).name}")
    return outcomes, notes


def page_report(outcomes, notes, engine, labels=None):
    lines = [f"page report (engine {engine}):"]
    for o in outcomes:
        s = _shape_of(o)
        shape = f"{s[0]} part(s), bars {list(s[1])}" if s else "no output"
        warn = ""
        extra = f"  [{notes[o.index]}]" if o.index in notes else ""
        if (labels or {}).get(o.index) == "text" and (
            s is None or o.notes < 40 or len(set(s[1])) > 1
        ):
            extra += "  [classed as text and output is thin: try --dpi 400 --enhance]"
        lines.append(f"  page {o.index:>3}: {shape}{warn}{extra}")
    return lines
