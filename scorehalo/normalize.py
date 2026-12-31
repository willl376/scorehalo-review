"""Timeline checks and conservative fixes for recognized MusicXML pages.

Report-only by default.  ``apply_safe_fixes`` only pads voices that end early
with invisible rests; it never moves, deletes or retimes notes.  Bars that are
too long, odd clefs and the like are reported for a human to judge.

Standalone:  python -m scorehalo.normalize IN.musicxml [--apply OUT.musicxml [--aggressive] [--repair-gaps]]
Aggressive (also SCOREHALO_NORMALIZE=2) additionally shortens the one mis-read note
when every other voice carries a matching stray gap; each fix is verified.
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from fractions import Fraction

_TYPES = (
    (Fraction(4), "whole", 0), (Fraction(3), "half", 1), (Fraction(2), "half", 0),
    (Fraction(3, 2), "quarter", 1), (Fraction(1), "quarter", 0),
    (Fraction(1, 2), "eighth", 0), (Fraction(1, 4), "16th", 0), (Fraction(1, 8), "32nd", 0),
)


def _txt(el, tag, default=None):
    found = el.find(tag)
    return found.text if found is not None and found.text is not None else default


def _timeline(measure):
    """Return ({(staff, voice): end_units}, {(staff, voice): last_child_index}, forwards)."""
    t = 0
    ends: dict = {}
    last: dict = {}
    forwards: list = []
    cur = None
    last_start = 0
    for i, el in enumerate(list(measure)):
        if el.tag == "note":
            if el.find("grace") is not None:
                continue
            key = (_txt(el, "staff", "1"), _txt(el, "voice", "1"))
            dur = int(_txt(el, "duration", "0"))
            if el.find("chord") is None:
                start = t
                last_start = t
                t += dur
            else:
                start = last_start
            ends[key] = max(ends.get(key, 0), start + dur)
            last[key] = i
            cur = key
        elif el.tag == "backup":
            if cur is not None:
                ends[cur] = max(ends[cur], t)
            t -= int(_txt(el, "duration", "0"))
        elif el.tag == "forward":
            dur = int(_txt(el, "duration", "0"))
            forwards.append((t, dur))
            t += dur
    if cur is not None:
        ends[cur] = max(ends[cur], t)
    return ends, last, forwards


def _sounding(measure):
    """(staff, voice, start, end) for every non-rest, non-grace note."""
    t = 0
    last_start = 0
    spans = []
    for el in list(measure):
        if el.tag == "note":
            if el.find("grace") is not None:
                continue
            dur = int(_txt(el, "duration", "0"))
            if el.find("chord") is None:
                start = t
                last_start = t
                t += dur
            else:
                start = last_start
            if el.find("rest") is None and dur > 0:
                spans.append((_txt(el, "staff", "1"), _txt(el, "voice", "1"), start, start + dur))
        elif el.tag == "backup":
            t -= int(_txt(el, "duration", "0"))
        elif el.tag == "forward":
            t += int(_txt(el, "duration", "0"))
    return spans


def _covered(measure, key, start, stop):
    """True when other voices on the same staff have sounding notes across [start, stop)."""
    spans = sorted((s, e) for st, v, s, e in _sounding(measure) if st == key[0] and v != key[1])
    pos = start
    for s, e in spans:
        if s > pos:
            break
        pos = max(pos, e)
        if pos >= stop:
            return True
    return pos >= stop


def _bar_units(div, beats, beat_type):
    return div * 4 * beats // beat_type


def _walk(root):
    """Yield (part, measure, expected_units) with attribute state carried forward."""
    for part in root.findall("part"):
        div, beats, beat_type = 1, 4, 4
        for m in part.findall("measure"):
            for attrs in m.findall("attributes"):
                if attrs.find("divisions") is not None:
                    div = int(attrs.find("divisions").text)
                tm = attrs.find("time")
                if tm is not None:
                    b, bt = tm.findall("beats"), tm.findall("beat-type")
                    beats = None
                    if len(b) == 1 and len(bt) == 1 and b[0].text and bt[0].text:
                        try:
                            beats = sum(int(x) for x in b[0].text.split("+"))
                            beat_type = int(bt[0].text)
                        except ValueError:
                            beats = None
            if beats is None:
                continue
            yield part, m, _bar_units(div, beats, beat_type), div


def analyze(root) -> list[dict]:
    findings: list[dict] = []
    clefs: dict = {}
    for part in root.findall("part"):
        for m in part.findall("measure"):
            for clef in m.findall("attributes/clef"):
                clefs.setdefault((part.get("id"), clef.get("number", "1")), []).append(
                    (m.get("number"), _txt(clef, "sign")))
    common = {k: Counter(s for _, s in v).most_common(1)[0][0] for k, v in clefs.items()}
    for (pid, staff), seq in clefs.items():
        for num, sign in seq:
            if sign != common[(pid, staff)] and sign == "C":
                findings.append({"code": "unusual_clef", "part": pid, "measure": num, "staff": staff,
                                 "detail": f"clef {sign} where the part otherwise uses {common[(pid, staff)]}",
                                 "fixable": False})
    for part, m, expected, div in _walk(root):
        if m.get("implicit") == "yes":
            continue
        ends, _, forwards = _timeline(m)
        for key, end in sorted(ends.items()):
            if end == expected:
                continue
            base = {"part": part.get("id"), "measure": m.get("number"), "staff": key[0], "voice": key[1],
                    "units": end, "expected": expected}
            if end < expected and _covered(m, key, end, expected):
                continue
            if end < expected:
                findings.append({**base, "code": "voice_short", "fixable": True,
                                 "detail": f"ends {expected - end} unit(s) early"})
            else:
                gaps = [f"{d}@{s}" for s, d in forwards]
                findings.append({**base, "code": "voice_long", "fixable": False,
                                 "detail": f"{end - expected} unit(s) too long; forward gaps in this bar (units@offset): {gaps or 'none'}{_gap_hint(m, expected, key)}"})
    return findings



_VALID = {24: "whole", 18: "half", 12: "half", 9: "quarter", 6: "quarter", 3: "eighth", 2: "16th", 1: "32nd"}


def _voice_parts(measure):
    """Per (staff, voice): note heads, forwards (attached to the next note's voice) and end time."""
    t = 0
    voices: dict = {}
    backups: list = []
    pending: list = []
    last_start = 0
    for el in list(measure):
        if el.tag == "note":
            if el.find("grace") is not None:
                continue
            key = (_txt(el, "staff", "1"), _txt(el, "voice", "1"))
            info = voices.setdefault(key, {"notes": [], "fwd": [], "end": 0})
            info["fwd"].extend(pending)
            pending = []
            dur = int(_txt(el, "duration", "0"))
            if el.find("chord") is None:
                start = t
                last_start = t
                t += dur
            else:
                start = last_start
            info["notes"].append((el, start, dur))
            info["end"] = max(info["end"], start + dur)
        elif el.tag == "backup":
            backups.append((el, t))
            t -= int(_txt(el, "duration", "0"))
            pending = []
        elif el.tag == "forward":
            dur = int(_txt(el, "duration", "0"))
            pending.append((el, t, dur))
            t += dur
    return voices, backups


def find_misread_duration(measure, expected):
    """Detect the 'one note too long, everyone else padded to follow' pattern.

    Every over-long voice is over by the same delta; all but one carry a single
    forward gap of that delta at the same offset, and the remaining voice has a
    note ending at that offset that can be shortened by delta to a standard
    value.  Returns a plan dict, or None.
    """
    voices, backups = _voice_parts(measure)
    over = {k: v for k, v in voices.items() if v["end"] > expected}
    if len(over) < 2 or any(v["end"] != expected + (next(iter(over.values()))["end"] - expected) for v in over.values()):
        return None
    delta = next(iter(over.values()))["end"] - expected
    culprits = [k for k, v in over.items() if not any(d == delta for _, _, d in v["fwd"])]
    others = [k for k in over if k not in culprits]
    if len(culprits) != 1 or not others:
        return None
    offsets = set()
    for k in others:
        gaps = [(el, o) for el, o, d in over[k]["fwd"] if d == delta]
        if len(gaps) != 1 or len(over[k]["fwd"]) != 1:
            return None
        offsets.add(gaps[0][1])
    if len(offsets) != 1:
        return None
    offset = offsets.pop()
    cul = over[culprits[0]]
    heads = [(el, s, d) for el, s, d in cul["notes"] if s + d == offset and (d - delta) in _VALID]
    if len(heads) < 1:
        return None
    first_start = min(s for _, s, _ in heads)
    ends_dur = {d for _, s, d in heads if s == first_start}
    if len(ends_dur) != 1:
        return None
    chosen = [el for el, s, d in heads if s == first_start]
    return {"delta": delta, "offset": offset, "voice": culprits[0], "notes": chosen,
            "old": ends_dur.pop(), "forwards": [el for k in others for el, _, d in over[k]["fwd"] if d == delta],
            "backups": backups}


def _run_lengths(measure):
    out, t = [], 0
    for el in list(measure):
        if el.tag == "note" and el.find("grace") is None and el.find("chord") is None:
            t += int(_txt(el, "duration", "0"))
        elif el.tag == "forward":
            t += int(_txt(el, "duration", "0"))
        elif el.tag == "backup":
            out.append(t)
            t = 0
    return out


def fix_misread_duration(measure, expected):
    """Apply the plan, then verify every voice ends exactly at `expected`; undo otherwise."""
    import copy
    plan = find_misread_duration(measure, expected)
    if plan is None:
        return None
    backup_copy = copy.deepcopy(measure)
    before = _run_lengths(measure)
    delta = plan["delta"]
    new_dur = plan["old"] - delta
    for el in plan["notes"]:
        el.find("duration").text = str(new_dur)
        if el.find("type") is not None:
            el.find("type").text = _VALID[new_dur]
        for dot in el.findall("dot"):
            el.remove(dot)
        if new_dur in (9, 18) and el.find("type") is not None:
            el.insert(list(el).index(el.find("type")) + 1, ET.Element("dot"))
    for el in plan["forwards"]:
        measure.remove(el)
    after = _run_lengths(measure)
    for el, b, a in zip([e for e in measure if e.tag == "backup"], before, after):
        el.find("duration").text = str(int(el.find("duration").text) - (b - a))
    ends, _, _ = _timeline(measure)
    if any(v != expected for v in ends.values()):
        measure[:] = list(backup_copy)
        return None
    return {"code": "fix_note_duration", "voice": plan["voice"], "delta": delta,
            "from": plan["old"], "to": new_dur, "offset": plan["offset"]}




def _runs(measure):
    """Split a measure at each <backup> into runs: elements, length, closing backup."""
    runs, cur, length = [], [], 0
    for el in list(measure):
        if el.tag == "backup":
            runs.append({"els": cur, "length": length, "backup": el})
            cur, length = [], 0
            continue
        cur.append(el)
        if el.tag == "forward":
            length += int(_txt(el, "duration", "0"))
        elif el.tag == "note" and el.find("grace") is None and el.find("chord") is None:
            length += int(_txt(el, "duration", "0"))
    runs.append({"els": cur, "length": length, "backup": None})
    return runs


def find_leading_gap(measure, expected):
    """Find voices that overflow because a leading <forward> is too big.

    Signature: a run longer than the bar whose closing <backup> equals the run's
    overlong length (the file was "balanced" around the error), with exactly one
    <forward> before its first note that is at least as large as the overflow.
    Returns a list of plans (possibly empty).
    """
    plans = []
    for run in _runs(measure):
        over = run["length"] - expected
        bk = run["backup"]
        if over <= 0 or bk is None or int(_txt(bk, "duration", "0")) != run["length"]:
            continue
        notes = [e for e in run["els"] if e.tag == "note" and e.find("grace") is None]
        if not notes:
            continue
        lead = [e for e in run["els"][:run["els"].index(notes[0])] if e.tag == "forward"]
        if len(lead) != 1:
            continue
        gap = int(_txt(lead[0], "duration", "0"))
        if gap < over:
            continue
        plans.append({"voice": (_txt(notes[0], "staff", "1"), _txt(notes[0], "voice", "1")),
                      "forward": lead[0], "gap": gap, "over": over, "backup": bk})
    return plans


def fix_leading_gap(measure, expected):
    """Shrink each leading forward by its overflow and reset the backup; verify or undo."""
    plans = find_leading_gap(measure, expected)
    if not plans:
        return []
    import copy
    snapshot = copy.deepcopy(measure)
    for p in plans:
        remaining = p["gap"] - p["over"]
        if remaining:
            p["forward"].find("duration").text = str(remaining)
        else:
            measure.remove(p["forward"])
        p["backup"].find("duration").text = str(expected)
    ends, _, _ = _timeline(measure)
    if any(v != expected for v in ends.values()):
        measure[:] = list(snapshot)
        return []
    return [{"code": "shrink_leading_gap", "tier": "suggested", "voice": p["voice"],
             "from": p["gap"], "to": p["gap"] - p["over"]} for p in plans]


def _gap_hint(measure, expected, key):
    if any(p["voice"] == key for p in find_leading_gap(measure, expected)):
        return "; suggested: shrink the leading forward (run with --repair-gaps)"
    return ""


def fix_synchronized_gaps(measure, expected):
    """Remove the same stray <forward> gap from every lane that is too long.

    Pattern: two or more lanes (notes between <backup>s) are over by the same
    delta.  Each has either one forward of exactly delta (removed), or none and a
    single longer leading forward at offset 0 (shortened by delta).  At least one
    lane must use removal, all removals must sit at one offset, and afterwards
    every touched voice must end exactly at `expected` or the bar is restored.
    """
    import copy
    lanes, run, fwds = [], 0, []
    for el in list(measure):
        if el.tag == "note":
            if el.find("grace") is None and el.find("chord") is None:
                run += int(_txt(el, "duration", "0"))
        elif el.tag == "forward":
            d = int(_txt(el, "duration", "0"))
            fwds.append((el, run, d))
            run += d
        elif el.tag == "backup":
            lanes.append((run, fwds, el))
            run, fwds = 0, []
    lanes.append((run, fwds, None))
    over = [ln for ln in lanes if ln[0] > expected]
    if len(over) < 2 or len({ln[0] for ln in over}) != 1:
        return []
    delta = over[0][0] - expected
    actions, offsets = [], set()
    for _, fw, bkp in over:
        same = [f for f in fw if f[2] == delta]
        longer = [f for f in fw if f[2] > delta and f[1] == 0]
        if len(same) == 1 and len(fw) == 1:
            actions.append(("remove", same[0][0], bkp))
            offsets.add(same[0][1])
        elif not same and len(longer) == 1:
            actions.append(("shorten", longer[0][0], bkp))
        else:
            return []
    if len(offsets) != 1:
        return []
    saved = copy.deepcopy(measure)
    for kind, fwd, bkp in actions:
        if kind == "remove":
            measure.remove(fwd)
        else:
            fwd.find("duration").text = str(int(fwd.find("duration").text) - delta)
        if bkp is not None:
            bkp.find("duration").text = str(int(bkp.find("duration").text) - delta)
    ends, _, _ = _timeline(measure)
    if any(v > expected for v in ends.values()) or any(
            b != r for b, r in zip(_backup_lengths(measure), _run_lengths(measure))):
        measure[:] = list(saved)
        return []
    return [{"code": "remove_gap" if k == "remove" else "shorten_gap", "units": delta,
             "offset": offsets.copy().pop() if k == "remove" else 0} for k, _, _ in actions]


def _backup_lengths(measure):
    return [int(_txt(el, "duration", "0")) for el in measure if el.tag == "backup"]


def _rests(units, div, staff, voice):
    rests = []
    left = Fraction(units, div)
    for value, name, dots in _TYPES:
        while left >= value and (value * div).denominator == 1:
            el = ET.Element("note", {"print-object": "no"})
            ET.SubElement(el, "rest")
            ET.SubElement(el, "duration").text = str(int(value * div))
            ET.SubElement(el, "voice").text = voice
            ET.SubElement(el, "type").text = name
            for _ in range(dots):
                ET.SubElement(el, "dot")
            ET.SubElement(el, "staff").text = staff
            rests.append(el)
            left -= value
    if left:
        el = ET.Element("note", {"print-object": "no"})
        ET.SubElement(el, "rest")
        ET.SubElement(el, "duration").text = str(int(left * div))
        ET.SubElement(el, "voice").text = voice
        ET.SubElement(el, "staff").text = staff
        rests.append(el)
    return rests


def apply_safe_fixes(root, aggressive: bool = False, repair_gaps: bool = False) -> list[dict]:
    changes: list[dict] = []
    for part, m, expected, div in _walk(root):
        if m.get("implicit") == "yes":
            continue
        if aggressive and div == 6:
            fixed = fix_misread_duration(m, expected)
            if fixed:
                changes.append({**fixed, "part": part.get("id"), "measure": m.get("number")})
        if repair_gaps:
            changes += [{**c, "part": part.get("id"), "measure": m.get("number")}
                        for c in fix_synchronized_gaps(m, expected)]
        if repair_gaps:
            changes += [{**c, "part": part.get("id"), "measure": m.get("number")}
                        for c in fix_leading_gap(m, expected)]
        ends, last, _ = _timeline(m)
        for key, end in sorted(ends.items(), key=lambda kv: -last[kv[0]]):
            if end >= expected:
                continue
            pad = expected - end
            kids = list(m)
            idx = last[key]
            while idx + 1 < len(kids) and kids[idx + 1].tag == "note" and kids[idx + 1].find("chord") is not None:
                idx += 1
            nxt = kids[idx + 1] if idx + 1 < len(kids) else None
            pos = idx + 1
            for rest in _rests(pad, div, key[0], key[1]):
                m.insert(pos, rest)
                pos += 1
            if nxt is not None and nxt.tag == "backup":
                nxt.find("duration").text = str(int(nxt.find("duration").text) + pad)
            changes.append({"code": "pad_voice", "part": part.get("id"), "measure": m.get("number"),
                            "staff": key[0], "voice": key[1], "units": pad})
    return changes


def normalize_xml(xml_text: str, apply: bool = False, aggressive: bool = False, repair_gaps: bool = False):
    """Return (xml_text, findings, changes).  xml_text only changes when apply is True."""
    import re
    doctype = re.search(r"<!DOCTYPE[^>]*>", xml_text)
    root = ET.fromstring(xml_text, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    findings = analyze(root)
    changes: list[dict] = []
    if apply:
        changes = apply_safe_fixes(root, aggressive=aggressive, repair_gaps=repair_gaps)
        if changes:
            ET.indent(root, space="  ")
            head = '<?xml version="1.0" encoding="UTF-8"?>\n' + (doctype.group(0) + "\n" if doctype else "")
            xml_text = head + ET.tostring(root, encoding="unicode")
    return xml_text, findings, changes


def _aggressive() -> bool:
    import os
    return os.environ.get("SCOREHALO_NORMALIZE", "") in ("2", "3")


def _repair_gaps() -> bool:
    import os
    return os.environ.get("SCOREHALO_NORMALIZE", "") == "3"


def _finding_key(f: dict) -> tuple:
    return tuple(f.get(k) for k in ("code", "part", "measure", "staff", "voice"))


def normalize_outcomes(outcomes, apply: bool = False, log=print) -> dict:
    """Check (and optionally pad) every OK page file in place; raw copies go to raw/."""
    from pathlib import Path
    from .storage import atomic_text

    report = {"applied": bool(apply), "pages": []}
    for outcome in outcomes:
        path = getattr(outcome, "musicxml_path", None)
        if not getattr(outcome, "ok", False) or not path:
            continue
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8")
            new_text, findings, changes = normalize_xml(text, apply=apply, aggressive=_aggressive(), repair_gaps=_repair_gaps())
        except (OSError, ET.ParseError, ValueError) as exc:
            report["pages"].append({"index": outcome.index, "error": str(exc)})
            log(f"  page {outcome.index:>3}: normalize skipped ({exc})")
            continue
        if changes:
            raw_dir = path.parent / "raw"
            raw_dir.mkdir(exist_ok=True)
            if not (raw_dir / path.name).exists():
                atomic_text(raw_dir / path.name, text)
            atomic_text(path, new_text)
        if apply:
            try:
                still = {_finding_key(f) for f in remaining_findings(new_text)}
            except (ET.ParseError, ValueError):
                still = {_finding_key(f) for f in findings}
            for f in findings:
                if f.get("fixable") and _finding_key(f) in still:
                    f["fixable"] = False
                    f["still_open"] = True
        open_issues = [f for f in findings if not (apply and f.get("fixable"))]
        report["pages"].append({"index": outcome.index, "findings": findings, "changes": changes})
        if findings or changes:
            log(f"  page {outcome.index:>3}: normalize {len(findings)} finding(s), "
                f"{len(changes)} fix(es), {len(open_issues)} left for review")
    return report


def format_finding(f: dict) -> str:
    where = f"{f['part']} bar {f['measure']}"
    if "voice" in f:
        where += f" staff {f['staff']} voice {f['voice']}"
    return f"{f['code']:<13} {where}: {f['detail']}"


def remaining_findings(xml_text: str) -> list[dict]:
    """Re-run the checks on (fixed) XML text and return what is still wrong."""
    return analyze(ET.fromstring(xml_text))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    src = argv[0]
    out = argv[argv.index("--apply") + 1] if "--apply" in argv else None
    aggressive = "--aggressive" in argv
    repair_gaps = "--repair-gaps" in argv
    with open(src, encoding="utf-8") as fh:
        text = fh.read()
    new_text, findings, changes = normalize_xml(text, apply=out is not None, aggressive=aggressive, repair_gaps=repair_gaps)
    for f in findings:
        print(format_finding(f))
    print(f"{len(findings)} finding(s), {len(changes)} fix(es)")
    if out is not None:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        print(f"wrote {out}")
        after = remaining_findings(new_text)
        print(f"after fixes: {len(after)} finding(s) remain")
        for f in after:
            print("  " + format_finding(f))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
