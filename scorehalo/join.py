"""Join per-page MusicXML documents into a single score (page concatenation).

Recognition backends work one page at a time, so a multi-page piece arrives as a
list of single-page ``score-partwise`` documents.  This module stitches them into
one continuous score by appending each page's measures to the matching part and
renumbering measures sequentially.  Page boundaries are marked with a
``<print new-page="yes"/>`` so a renderer starts each source page on a new page.

Assumptions (kept deliberately simple and documented):
* Every page is MusicXML ``score-partwise``.
* Parts are matched across pages by STAFF COUNT, not by ``id``: homr numbers parts
  per page in discovery order, so ``P1`` may be the piano on one page and the
  singer on the next (pass ``match_by_staves=False`` for the old id matching).
* Part-ID sets may differ between pages (real homr output gains a part on some
  pages); missing or duplicate IDs within one page are rejected.
* The document header is taken from the **first** page.  The part list is the
  ordered *union* of part ids across all pages; ids absent from the first page's
  list get a synthesised ``<score-part>``.
* A part absent from a page is padded with empty bars (one per bar on that page)
  so every track stays aligned in time.
* Only measures are joined; per-page ``<attributes>`` are preserved as-is.
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from pathlib import Path

from .attrs import normalize_attributes
from .clefs import declaration_inventory

_XML_DECL = '<?xml version="1.0" encoding="UTF-8"?>\n'


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(parent: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in parent if _localname(c.tag) == name]


def _staff_count(part: ET.Element) -> int:
    """Staves a part really uses: the largest <staves> declared or <staff> used."""
    count = 1
    for attributes in part.iter("attributes"):
        value = (attributes.findtext("staves") or "").strip()
        if value.isdigit():
            count = max(count, int(value))
    for note in part.iter("note"):
        value = (note.findtext("staff") or "").strip()
        if value.isdigit():
            count = max(count, int(value))
    return count


def _strip_part_key(items):
    """Make clef-inventory records comparable after part ids are re-assigned."""
    out = []
    for item in items:
        if isinstance(item, dict):
            item = {k: v for k, v in item.items() if k != "part"}
        out.append(item)
    return out


def _assign_tracks(roots: list[ET.Element]):
    """Map each page's part ids onto joined tracks by staff count.

    homr numbers parts per page in the order it finds them, so on one page P1 may
    be the two-staff piano and on the next P1 may be the one-staff singer.
    Joining by the raw id then glues the singer's bars onto the piano part.
    Here a page part goes to the first not-yet-used track with the same staff
    count; if none exists a new track is opened, so no part is dropped.

    Returns (track_staves, page_maps): track_staves maps track id -> staff
    count in creation order, page_maps[i] maps page i's part id -> track id.
    """
    track_staves: dict[str, int] = {}
    page_maps: list[dict[str, str]] = []
    for root in roots:
        used: set[str] = set()
        mapping: dict[str, str] = {}
        for part in _children(root, "part"):
            staves = _staff_count(part)
            track = next(
                (t for t, n in track_staves.items() if n == staves and t not in used),
                None,
            )
            if track is None:
                track = f"P{len(track_staves) + 1}"
                track_staves[track] = staves
            used.add(track)
            mapping[part.get("id")] = track
        page_maps.append(mapping)
    return track_staves, page_maps



def _declared_key(measure):
    vals = [(k.findtext("fifths") or "").strip()
            for a in _children(measure, "attributes") for k in _children(a, "key")]
    vals = [v for v in vals if v.lstrip("-").isdigit()]
    return int(vals[-1]) if vals else None


def _all_rests(measure):
    notes = _children(measure, "note")
    return bool(notes) and all(n.find("rest") is not None for n in notes)


def _spurious_bar_findings(index: int, parts: list) -> list[dict]:
    """Report-only: a bar that is rest-only in every part while the key flips A->B->A.

    A real key change does not usually vanish one bar later, and a rest-only bar in
    *every* part next to it is the signature of a bar invented at a system break.
    """
    if not parts:
        return []
    bars = [_children(p, "measure") for p in parts]
    found = []
    for i in range(min(len(b) for b in bars)):
        if not all(_all_rests(b[i]) for b in bars):
            continue
        flips = set()
        for b in bars:
            before = None
            for earlier in b[:i]:
                key = _declared_key(earlier)
                before = key if key is not None else before
            now = _declared_key(b[i])
            after = _declared_key(b[i + 1]) if i + 1 < len(b) else None
            if before is not None and now is not None and now != before and after == before:
                flips.add((before, now))
        if flips:
            before, now = sorted(flips)[0]
            found.append({
                "code": "spurious_rest_bar",
                "message": f"page {index} bar {i + 1}: rest-only in every part and the key flips "
                           f"{before} -> {now} -> {before}; likely a bar invented at a system break "
                           "(compare with the source page)",
                "severity": "warning",
                "page": index,
                "bar": i + 1,
            })
    return found


def layout_findings(documents: list[str]) -> list[dict]:
    """Per-page checks that join-by-id used to hide. Read-only; never repairs.

    * part_bar_count_mismatch: parts on one page have different bar counts.
    * part_staff_count_changed: a part's staff count differs from the same
      part id seen on an earlier page (can indicate mis-detected staff layout).
    """
    findings: list[dict] = []
    prev_staff: dict[str, int] = {}
    for index, doc in enumerate(documents, 1):
        root = ET.fromstring(doc)
        parts = _children(root, "part")
        counts = {p.get("id"): len(_children(p, "measure")) for p in parts}
        findings.extend(_spurious_bar_findings(index, parts))
        if len(set(counts.values())) > 1:
            findings.append({
                "code": "part_bar_count_mismatch",
                "message": f"page {index}: parts have different bar counts {counts}; "
                           "check source (a part may have dropped bars)",
                "severity": "warning",
                "page": index,
            })
        for part in parts:
            pid = part.get("id")
            if not pid:
                continue
            staves = _staff_count(part)
            if pid in prev_staff and prev_staff[pid] != staves:
                findings.append({
                    "code": "part_staff_count_changed",
                    "message": (
                        f"page {index}: part {pid} staff count changed "
                        f"from {prev_staff[pid]} to {staves}"
                    ),
                    "severity": "warning",
                    "page": index,
                })
            prev_staff[pid] = staves
    return findings


def _display_order(roots, track_staves, page_maps):
    # Order tracks the way most full pages list them (top to bottom).
    from collections import Counter
    most = max(len(m) for m in page_maps)
    orders = []
    for root, mapping in zip(roots, page_maps):
        if len(mapping) == most:
            orders.append(tuple(mapping[q.get("id")] for q in _children(root, "part")))
    counts = Counter(orders)
    top = max(counts.values())
    best = next(o for o in orders if counts[o] == top)
    order = list(best)
    order += [t for t in track_staves if t not in order]
    return order


def join_musicxml(
    documents: list[str], *, new_page: bool = True, match_by_staves: bool = True
) -> str:
    """Join a list of single-page MusicXML strings into one score.

    Returns the joined MusicXML document as a string.  Raises ``ValueError`` if
    the list is empty or a document is not ``score-partwise``.
    """
    if not documents:
        raise ValueError("no documents to join")

    roots = [ET.fromstring(doc) for doc in documents]
    for index, root in enumerate(roots):
        if _localname(root.tag) != "score-partwise":
            raise ValueError(
                f"document {index} has root <{_localname(root.tag)}>, expected <score-partwise>"
            )

    # NOTE (Big Pickle, 2026-11-03): the review bundle made a differing part-ID
    # set across pages a hard error.  Real homr output varies its part set page
    # to page (106-page songbook: P1 on some pages, P1+P2 on others, P1+P2+P3 on
    # one), and the union-of-parts join below is what preserves every note.  A
    # hard block made every such book unjoinable, so it is deliberately not
    # installed.  Missing/duplicate IDs are still rejected.
    for root in roots:
        ids = [p.get("id") for p in _children(root, "part")]
        if any(not pid for pid in ids) or len(ids) != len(set(ids)):
            raise ValueError("Missing or duplicate part IDs")
    from .staffmerge import normalise_pages
    normalise_pages(roots)
    documents = [ET.tostring(r, encoding="unicode") for r in roots]
    first = roots[0]

    # Parts are joined onto "tracks".  By default a track is a staff-count class
    # (see _assign_tracks) so a page whose P1 is the singer and a page whose P1 is
    # the piano do not get glued together.  match_by_staves=False restores the
    # old behaviour of joining by the raw part id.
    if match_by_staves:
        track_staves, page_maps = _assign_tracks(roots)
        ordered_parts = _display_order(roots, track_staves, page_maps)
    else:
        page_maps = [
            {p.get("id"): p.get("id") for p in _children(root, "part")}
            for root in roots
        ]
        ordered_parts = []
        for root in roots:
            for part in _children(root, "part"):
                part_id = part.get("id")
                if part_id and part_id not in ordered_parts:
                    ordered_parts.append(part_id)
    if not ordered_parts:
        raise ValueError("no <part> elements found in any document")

    result = ET.Element("score-partwise", {"version": first.get("version", "4.0")})

    # Carry over header content (work, identification, defaults, credits, ...).
    for child in first:
        if _localname(child.tag) in ("part-list", "part"):
            continue
        result.append(copy.deepcopy(child))

    # Part list: first page's entries, plus synthesised entries for union-only ids.
    part_list_src = _children(first, "part-list")
    new_part_list = ET.Element("part-list")
    known_ids: set[str | None] = set()
    if part_list_src:
        for score_part in _children(part_list_src[0], "score-part"):
            entry = copy.deepcopy(score_part)
            track = page_maps[0].get(score_part.get("id"))
            if track is None or track in known_ids:
                continue
            entry.set("id", track)
            new_part_list.append(entry)
            known_ids.add(track)
    for part_id in ordered_parts:
        if part_id not in known_ids:
            score_part = ET.SubElement(new_part_list, "score-part", {"id": part_id})
            ET.SubElement(score_part, "part-name").text = f"Part {part_id}"
    if not _children(new_part_list, "part-group"):
        by_id = {sp.get("id"): sp for sp in _children(new_part_list, "score-part")}
        if set(by_id) == set(ordered_parts):
            for sp in list(new_part_list):
                new_part_list.remove(sp)
            for pid in ordered_parts:
                new_part_list.append(by_id[pid])
    result.append(new_part_list)

    counters: dict[str, int] = {pid: 0 for pid in ordered_parts}
    doc_measures = [
        max((len(_children(p, "measure")) for p in _children(root, "part")), default=0)
        for root in roots
    ]
    pad_positions: dict[str, set[int]] = {}

    for part_id in ordered_parts:
        part_el = ET.SubElement(result, "part", {"id": part_id})
        for doc_index, root in enumerate(roots):
            source_part = next(
                (
                    p
                    for p in _children(root, "part")
                    if page_maps[doc_index].get(p.get("id")) == part_id
                ),
                None,
            )
            if source_part is None:
                # Keep this track in time with the others: one empty bar per bar of the document.
                for pad_index in range(doc_measures[doc_index]):
                    counters[part_id] += 1
                    pad = ET.Element("measure", {"number": str(counters[part_id])})
                    if new_page and doc_index > 0 and pad_index == 0:
                        ET.SubElement(pad, "print", {"new-page": "yes"})
                    pad_positions.setdefault(part_id, set()).add(counters[part_id] - 1)
                    part_el.append(pad)
                continue
            for measure_index, measure in enumerate(_children(source_part, "measure")):
                joined = copy.deepcopy(measure)
                counters[part_id] += 1
                joined.set("number", str(counters[part_id]))
                if new_page and doc_index > 0 and measure_index == 0:
                    # Insert new-page print before notes/attributes if possible
                    print_el = ET.Element("print", {"new-page": "yes"})
                    inserted = False
                    for idx, child in enumerate(list(joined)):
                        if _localname(child.tag) in ("attributes", "direction", "note", "backup", "forward", "sound", "barline"):
                            joined.insert(idx, print_el)
                            inserted = True
                            break
                    if not inserted:
                        joined.insert(0, print_el)
                part_el.append(joined)

    expected = {pid: [] for pid in ordered_parts}
    for doc_index, document in enumerate(documents):
        for pid, measures in declaration_inventory(document).items():
            expected[page_maps[doc_index][pid]].extend(_strip_part_key(measures))
    serialized = ET.tostring(result, encoding="unicode")
    actual = {}
    for pid, measures in declaration_inventory(serialized).items():
        skip = pad_positions.get(pid, set())
        actual[pid] = _strip_part_key([m for i, m in enumerate(measures) if i not in skip])
    if actual != expected:
        raise ValueError("Clef declarations changed during joining; output blocked")
    normalize_attributes(result)
    ET.indent(result, space="  ")
    return _XML_DECL + ET.tostring(result, encoding="unicode")


def join_files(
    paths: list[str], out_path: str, *, new_page: bool = True, match_by_staves: bool = True
) -> str:
    """Read MusicXML files, join them, write ``out_path``, and return the result."""
    documents = [Path(p).read_text(encoding="utf-8") for p in paths]
    joined = join_musicxml(
        documents, new_page=new_page, match_by_staves=match_by_staves
    )
    Path(out_path).write_text(joined, encoding="utf-8")
    return joined
