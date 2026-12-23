"""Read-only timing diagnostics. No source-image accuracy claim or auto-repair.
Unsupported meter forms are reported as not assessable. Underfull measures are
not errors: pickups, cadenzas and split measures require source review.
"""
import xml.etree.ElementTree as ET
from fractions import Fraction
from .clefs import audit_clefs
from .part_checks import part_checks

def local(tag):
    return tag.rsplit("}", 1)[-1]

def children(el, name):
    return [c for c in el if local(c.tag) == name]

def child(el, name):
    return next(iter(children(el, name)), None)

def text(el, name, default=None):
    c = child(el, name)
    return (c.text or "").strip() if c is not None else default

def lane_checks(root):
    """Per staff/voice duration check. Read-only; reports, never repairs.

    Sums each (staff, voice) lane of every measure and compares it to the
    meter. Flags lanes longer than the bar (lane_overfull) and lanes whose
    difference from the bar is a fraction of a beat with a factor of three
    (lane_triplet_mismatch), the signature of a mis-read or misplaced
    triplet. Plain short lanes (rests, split voices) stay quiet.
    """
    out = []

    def meter_of(attrs):
        for t in children(attrs, "time"):
            try:
                if t.get("number"):
                    return None
                beats, units = children(t, "beats"), children(t, "beat-type")
                if not beats or len(beats) != len(units):
                    return None
                total = sum((sum(Fraction(b) for b in (a.text or "").split("+"))
                             * 4 / Fraction(u.text)
                             for a, u in zip(beats, units)), Fraction(0))
                return total if total > 0 else None
            except (ValueError, TypeError, ZeroDivisionError):
                return None
        return "keep"

    for part in children(root, "part"):
        pid, divisions, meter = part.get("id"), None, None
        for ordinal, measure in enumerate(children(part, "measure"), 1):
            number = measure.get("number", str(ordinal))
            lanes, whole_rest = {}, False
            pending, last_key = Fraction(0), None
            for el in measure:
                kind = local(el.tag)
                if kind == "attributes":
                    d = text(el, "divisions")
                    try:
                        if d is not None and Fraction(d) > 0:
                            divisions = Fraction(d)
                    except (ValueError, ZeroDivisionError):
                        divisions = None
                    new = meter_of(el)
                    if new != "keep":
                        meter = new
                elif kind in ("note", "forward"):
                    if kind == "note":
                        if child(el, "grace") is not None or child(el, "chord") is not None:
                            continue
                        rest = child(el, "rest")
                        if rest is not None and rest.get("measure") == "yes":
                            whole_rest = True
                    if not divisions:
                        continue
                    try:
                        dur = Fraction(text(el, "duration")) / divisions
                    except (ValueError, TypeError, ZeroDivisionError):
                        continue
                    if kind == "forward" and text(el, "voice") is None:
                        pending += dur   # belongs to the next note's lane
                        continue
                    key = (text(el, "staff", "1"), text(el, "voice", "1"))
                    lanes[key] = lanes.get(key, Fraction(0)) + dur + pending
                    pending, last_key = Fraction(0), key
            if pending and last_key is not None:
                lanes[last_key] = lanes.get(last_key, Fraction(0)) + pending
            if (not meter or not lanes or whole_rest
                    or measure.get("implicit") == "yes"
                    or measure.get("non-controlling") == "yes"):
                continue
            for (staff, voice), total in sorted(lanes.items()):
                diff = total - meter
                if diff == 0:
                    continue
                where = f"staff {staff} voice {voice}"
                if diff.denominator % 3 == 0:
                    out.append(dict(
                        code="lane_triplet_mismatch", part=pid, measure=number,
                        severity="warning",
                        message=f"{where} totals {total} beats; meter is {meter}. "
                                "A fraction of a third points to a mis-read or "
                                "misplaced triplet; check the source."))
                elif diff > 0:
                    out.append(dict(
                        code="lane_overfull", part=pid, measure=number,
                        severity="warning",
                        message=f"{where} totals {total} beats; meter is {meter}. "
                                "Too long for the bar; check the source."))
    return out


def tuplet_checks(root):
    """Flag tuplet groups that cannot be a complete tuplet. Read-only.

    A marked group (tuplet start..stop) is complete when its written value
    (type and dots, ignoring the time-modification) divided by the actual-note
    count is itself a plain note value. Quarter+eighth in 3:2 qualifies (3
    eighths); two quarters in 3:2 do not (a third note is missing), nor does a
    lone quarter. MuseScore draws such bars in red even when forward elements
    make the voice add up to the full bar.
    """
    out = []
    types = {"breve": Fraction(8), "whole": Fraction(4), "half": Fraction(2),
             "quarter": Fraction(1), "eighth": Fraction(1, 2),
             "16th": Fraction(1, 4), "32nd": Fraction(1, 8),
             "64th": Fraction(1, 16)}

    def plain_value(x):
        if x <= 0:
            return False
        n, d = x.numerator, x.denominator
        return (n & (n - 1) == 0) and (d & (d - 1) == 0)

    for part in children(root, "part"):
        pid = part.get("id")
        for ordinal, measure in enumerate(children(part, "measure"), 1):
            number = measure.get("number", str(ordinal))
            open_groups = {}
            for el in children(measure, "note"):
                if child(el, "chord") is not None or child(el, "grace") is not None:
                    continue
                key = (text(el, "staff", "1"), text(el, "voice", "1"))
                tm = child(el, "time-modification")
                typ = text(el, "type")
                marks = [t.get("type") for nt in children(el, "notations")
                         for t in children(nt, "tuplet")]
                if tm is None or typ not in types:
                    continue
                try:
                    actual = Fraction(text(tm, "actual-notes", "1"))
                except (ValueError, ZeroDivisionError):
                    continue
                dots = len(children(el, "dot"))
                written = types[typ] * (2 - Fraction(1, 2 ** dots))
                if "start" in marks:
                    open_groups[key] = [Fraction(0), actual]
                group = open_groups.get(key)
                if group is not None:
                    group[0] += written
                if "stop" in marks and group is not None:
                    total, act = open_groups.pop(key)
                    if not plain_value(total / act):
                        out.append(dict(
                            code="tuplet_incomplete", part=pid, measure=number,
                            severity="warning",
                            message=f"staff {key[0]} voice {key[1]}: a {act}-note "
                                    "tuplet group is missing notes (written "
                                    f"length {total}); likely a lost triplet "
                                    "note. Check the source."))
    return out


def verify_musicxml(xml):
    findings, events = [], []
    def flag(code, message, part=None, measure=None, severity="warning"):
        findings.append(dict(code=code, message=message, part=part,
                             measure=measure, severity=severity))
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        flag("xml_parse", str(exc), severity="error")
        return dict(source_review="not_performed", findings=findings, events=events)
    for part in children(root, "part"):
        pid = part.get("id")
        divisions, meter, staves = None, None, None
        for ordinal, measure in enumerate(children(part, "measure"), 1):
            number = measure.get("number", str(ordinal))
            cursor, extent, previous_onset = Fraction(0), Fraction(0), None
            has_timed = False
            duration_flagged = False
            for element in measure:
                kind = local(element.tag)
                if kind == "attributes":
                    value = text(element, "divisions")
                    if value is not None:
                        try:
                            divisions = Fraction(value)
                            if divisions <= 0: raise ValueError("nonpositive divisions")
                        except (ValueError, ZeroDivisionError):
                            divisions = None
                            flag("divisions", "Invalid divisions", pid, number)
                    value = text(element, "staves")
                    if value is not None:
                        try: staves = int(value)
                        except ValueError: flag("staves", "Invalid staves", pid, number)
                    times = children(element, "time")
                    if times:
                        meter = None
                        try:
                            if len(times) != 1 or times[0].get("number"):
                                raise ValueError("staff-specific meter")
                            beats, units = children(times[0], "beats"), children(times[0], "beat-type")
                            if not beats or len(beats) != len(units): raise ValueError("unsupported meter")
                            meter = sum((sum(Fraction(b) for b in (a.text or "").split("+")) * 4 /
                                         Fraction(u.text) for a, u in zip(beats, units)), Fraction(0))
                            if meter <= 0: raise ValueError("nonpositive meter")
                        except (ValueError, TypeError, ZeroDivisionError):
                            meter = None
                            flag("meter_unassessed", "Meter form not assessed", pid, number, "info")
                    continue
                if kind not in {"note", "backup", "forward"}: continue
                if kind == "note" and child(element, "grace") is not None: continue
                value = text(element, "duration")
                try:
                    if divisions is None: raise ValueError("missing divisions")
                    duration = Fraction(value) / divisions
                    if duration < 0: raise ValueError("negative duration")
                except (ValueError, TypeError, ZeroDivisionError):
                    if not duration_flagged:
                        flag("duration_unassessed", "Missing/invalid duration or divisions", pid, number)
                        duration_flagged = True
                    continue
                if kind == "backup":
                    cursor -= duration
                    previous_onset = None
                    if cursor < 0: flag("negative_cursor", "Backup precedes measure start", pid, number)
                elif kind == "forward":
                    cursor += duration
                    previous_onset = None
                    extent = max(extent, cursor)
                else:
                    has_timed = True
                    chord = child(element, "chord") is not None
                    onset = previous_onset if chord and previous_onset is not None else cursor
                    if chord and previous_onset is None:
                        flag("orphan_chord", "Chord note without preceding onset", pid, number)
                    if not chord:
                        previous_onset = onset
                        cursor += duration
                    extent = max(extent, onset + duration)
                    staff = text(element, "staff", "1")
                    try:
                        if int(staff) < 1 or (staves is not None and int(staff) > staves):
                            flag("staff_reference", "Staff outside declared range", pid, number)
                    except ValueError: flag("staff_reference", "Invalid staff number", pid, number)
                    pitch = child(element, "pitch")
                    events.append(dict(part=pid, measure=number, measure_ordinal=ordinal,
                        onset=str(onset), duration=str(duration), staff=staff,
                        voice=text(element, "voice", "1"), rest=child(element, "rest") is not None,
                        pitch=None if pitch is None else dict(step=text(pitch,"step"),
                            alter=text(pitch,"alter","0"), octave=text(pitch,"octave"))))
            if meter is not None and extent > meter:
                flag("overfull_measure", f"Extent {extent} exceeds meter length {meter}; check source (may be intentional)", pid, number,
                     "info" if measure.get("implicit") == "yes" or measure.get("non-controlling") == "yes" else "warning")
            if not has_timed:
                flag("no_timed_notes", "No assessable non-grace notes/rests", pid, number, "info")
    findings.extend(lane_checks(root))
    findings.extend(tuplet_checks(root))
    findings.extend(part_checks(root))
    clef_report = audit_clefs(xml)
    findings.extend(clef_report["findings"])
    return dict(source_review="not_performed", findings=findings, events=events, clefs=clef_report)


def summary(report: dict) -> dict:
    """Compact copy for manifests: findings and clef declarations, no per-note detail.

    The full report (with ``events`` and ``clefs.note_assignments``) belongs in
    ``verification.json``; embedding it in every manifest entry made a one-page
    manifest ~160 kB and a whole-book manifest tens of MB.
    """
    clefs = report.get("clefs") or {}
    return {
        "source_review": report.get("source_review", "not_performed"),
        "findings": report.get("findings", []),
        "clefs": {
            "declarations": clefs.get("declarations", []),
            "findings": clefs.get("findings", []),
            "declaration_count": len(clefs.get("declarations", [])),
            "note_assignment_count": len(clefs.get("note_assignments", [])),
        },
    }

