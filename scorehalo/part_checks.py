"""Cross-part and per-bar structure checks. Read-only; reports, never repairs.

Part length mismatches are warnings because a viewer such as MuseScore refuses
to load them cleanly. Underfull bars are info only: pickups, cadenzas and
split measures are legitimate, so they need source review, not a verdict.
"""
from fractions import Fraction


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _kids(el, name):
    return [c for c in el if _local(c.tag) == name]


def _txt(el, name):
    for c in _kids(el, name):
        return (c.text or "").strip()
    return ""


def _finding(code, message, part, measure, severity):
    return dict(code=code, message=message, part=part, measure=measure,
                severity=severity)


def _meter(attrs):
    for t in _kids(attrs, "time"):
        try:
            beats = _txt(t, "beats")
            unit = Fraction(_txt(t, "beat-type"))
            total = sum(Fraction(b) for b in beats.split("+"))
            return total * 4 / unit
        except (ValueError, ZeroDivisionError):
            return None
    return "keep"


def _first_signature(part):
    for m in _kids(part, "measure"):
        for a in _kids(m, "attributes"):
            for t in _kids(a, "time"):
                return f"{_txt(t, 'beats')}/{_txt(t, 'beat-type')}"
    return None


def meter_checks(root):
    sigs = {p.get("id"): _first_signature(p) for p in _kids(root, "part")}
    known = {k: v for k, v in sigs.items() if v}
    if len(set(known.values())) <= 1:
        return []
    detail = ", ".join(f"{k}={v}" for k, v in known.items())
    return [_finding(
        "meter_disagreement",
        f"Parts declare different time signatures ({detail}). Cut time "
        "read as 4/4 in one part is a common cause; check the source.",
        None, None, "warning")]


def part_checks(root):
    findings = []
    parts = _kids(root, "part")
    counts = {p.get("id"): len(_kids(p, "measure")) for p in parts}
    if len(set(counts.values())) > 1:
        detail = ", ".join(f"{k}={v}" for k, v in counts.items())
        findings.append(_finding(
            "part_length_mismatch",
            f"Parts have different measure counts ({detail}); bars after "
            "the shorter part ends will not line up. Check the source.",
            None, None, "warning"))
    for part in parts:
        pid = part.get("id")
        measures = _kids(part, "measure")
        divisions, meter = None, None
        for ordinal, m in enumerate(measures, 1):
            lanes, cursor = {}, {}
            whole_rest = False
            for el in m:
                kind = _local(el.tag)
                if kind == "attributes":
                    d = _txt(el, "divisions")
                    if d.isdigit() and int(d) > 0:
                        divisions = Fraction(int(d))
                    new = _meter(el)
                    if new != "keep":
                        meter = new
                elif kind == "note":
                    if _kids(el, "grace") or not divisions:
                        continue
                    for r in _kids(el, "rest"):
                        if r.get("measure") == "yes":
                            whole_rest = True
                    key = (_txt(el, "staff") or "1", _txt(el, "voice") or "1")
                    if _kids(el, "chord"):
                        continue
                    try:
                        dur = Fraction(_txt(el, "duration")) / divisions
                    except (ValueError, ZeroDivisionError):
                        continue
                    cursor[key] = cursor.get(key, Fraction(0)) + dur
            if whole_rest or not meter or not cursor:
                continue
            if ordinal in (1, len(measures)):
                continue
            top = max(cursor.values())
            if top < meter:
                findings.append(_finding(
                    "underfull_measure",
                    f"Longest voice is {top} beats; meter is {meter}. "
                    "May be a pickup or split bar; check the source "
                    "(a lost triplet is a common cause).",
                    pid, m.get("number", str(ordinal)), "info"))
    findings.extend(meter_checks(root))
    return findings
