"""Split bars that hold two bars of music because HOMR missed a barline.

Report-first. A bar is split only when ALL of these hold:
  - its length is exactly twice the meter (in every staff and voice)
  - no note or rest crosses the midpoint (nothing is cut or retimed)
  - at most about 1 bar in 5 of the part is a candidate
  - splitting the candidates in all parts does not make the parts'
    bar counts further apart than they already are
Anything else is left alone and reported. Standalone:
  python -m scorehalo.splitbars IN.musicxml [--apply OUT.musicxml]
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET

POSITIONAL = ("direction", "harmony", "figured-bass", "sound")


def _int(el, tag, default=0):
    f = el.find(tag)
    try:
        return int(f.text) if f is not None and f.text else default
    except ValueError:
        return default


def _txt(el, tag, default):
    f = el.find(tag)
    return f.text.strip() if f is not None and f.text else default


def _plan(m, expected):
    """Return (first, second) lists of (element, start, duration), or None."""
    if expected <= 0:
        return None
    halves = ([], [])
    pos = total = 0
    last_half = 0
    timed = [0, 0]
    for el in list(m):
        tag = el.tag
        if tag == "backup":
            pos -= _int(el, "duration")
            continue
        if tag == "forward":
            pos += _int(el, "duration")
            total = max(total, pos)
            continue
        if tag == "note":
            if el.find("chord") is not None:
                halves[last_half].append((el, None, 0))
                continue
            if el.find("grace") is not None:
                last_half = 0 if pos < expected else 1
                halves[last_half].append((el, pos, 0))
                continue
            dur = _int(el, "duration")
            if pos < expected < pos + dur:
                return None
            last_half = 0 if pos < expected else 1
            timed[last_half] += 1
            halves[last_half].append((el, pos, dur))
            pos += dur
            total = max(total, pos)
        elif tag == "barline":
            right = el.get("location", "right") == "right"
            halves[1 if right else 0].append((el, None, 0))
        elif tag in POSITIONAL:
            halves[0 if pos < expected else 1].append((el, pos, 0))
        elif tag == "attributes":
            halves[0 if pos < expected else 1].append((el, None, 0))
        else:
            halves[0].append((el, None, 0))
    if total != 2 * expected or not (timed[0] and timed[1]):
        return None
    return halves


def _rebuild(items, offset):
    out, cursor = [], 0
    for el, start, dur in items:
        if start is not None:
            rel = start - offset
            if rel < cursor:
                b = ET.Element("backup")
                ET.SubElement(b, "duration").text = str(cursor - rel)
                out.append(b)
            elif rel > cursor:
                f = ET.Element("forward")
                ET.SubElement(f, "duration").text = str(rel - cursor)
                out.append(f)
            cursor = rel + dur
        out.append(el)
    return out


def _fix_beams(children):
    state, bad = {}, set()
    notes = [e for e in children if e.tag == "note"]
    for n in notes:
        key0 = (_txt(n, "staff", "1"), _txt(n, "voice", "1"))
        for b in n.findall("beam"):
            key = key0 + (b.get("number", "1"),)
            v = (b.text or "").strip()
            if v == "begin":
                state[key] = True
            elif v in ("continue", "end"):
                if not state.get(key):
                    bad.add(key)
                if v == "end":
                    state[key] = False
    bad |= {k for k, v in state.items() if v}
    if not bad:
        return
    for n in notes:
        key0 = (_txt(n, "staff", "1"), _txt(n, "voice", "1"))
        for b in n.findall("beam"):
            if key0 + (b.get("number", "1"),) in bad:
                n.remove(b)


def _walk(part):
    div, beats, beattype = 1, 4, 4
    for m in part.findall("measure"):
        for a in m.findall("attributes"):
            if a.find("divisions") is not None:
                div = _int(a, "divisions", div)
            tm = a.find("time")
            if tm is not None:
                b, bt = _int(tm, "beats", 0), _int(tm, "beat-type", 0)
                if b and bt:
                    beats, beattype = b, bt
        yield m, div * 4 * beats // beattype


def split_merged_bars(xml_text, apply=False):
    """Return (xml_text, findings, changes)."""
    doctype = re.search(r"<!DOCTYPE[^>]*>", xml_text)
    root = ET.fromstring(xml_text)
    parts = root.findall("part")
    counts = {p.get("id"): len(p.findall("measure")) for p in parts}
    found = {}
    for part in parts:
        pid = part.get("id")
        cands = []
        for m, expected in _walk(part):
            if m.get("implicit") == "yes":
                continue
            plan = _plan(m, expected)
            if plan is not None:
                cands.append((m, plan, expected))
        if cands:
            found[pid] = cands
    if not found:
        return xml_text, [], []
    after = {k: n + len(found.get(k, ())) for k, n in counts.items()}
    spread_before = max(counts.values()) - min(counts.values())
    spread_after = max(after.values()) - min(after.values())
    capped = all(len(c) <= max(1, counts[k] // 5) for k, c in found.items())
    ok = capped and spread_after <= spread_before
    findings, changes = [], []
    for pid, cands in found.items():
        for m, _, _ in cands:
            findings.append({"code": "merged_bar", "part": pid,
                             "measure": m.get("number"), "fixable": ok})
    if not (apply and ok):
        return xml_text, findings, changes
    for part in parts:
        cands = found.get(part.get("id"))
        if not cands:
            continue
        for m, (first, second), expected in cands:
            number = m.get("number")
            for k in list(m):
                m.remove(k)
            a = _rebuild(first, 0)
            b = _rebuild(second, expected)
            _fix_beams(a)
            _fix_beams(b)
            for el in a:
                m.append(el)
            new = ET.Element("measure")
            for el in b:
                new.append(el)
            part.insert(list(part).index(m) + 1, new)
            changes.append({"code": "split_bar", "part": part.get("id"),
                            "measure": number})
        for i, mm in enumerate(part.findall("measure"), 1):
            mm.set("number", str(i))
    ET.indent(root, space="  ")
    head = '<?xml version="1.0" encoding="UTF-8"?>\n'
    head += (doctype.group(0) + "\n") if doctype else ""
    return head + ET.tostring(root, encoding="unicode"), findings, changes


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    out = argv[argv.index("--apply") + 1] if "--apply" in argv else None
    with open(argv[0], encoding="utf-8") as fh:
        text = fh.read()
    new, findings, changes = split_merged_bars(text, apply=out is not None)
    for f in findings:
        state = "will split" if f["fixable"] else "left alone (counts would not match)"
        print(f"merged_bar  {f['part']} bar {f['measure']}: {state}")
    print(f"{len(findings)} finding(s), {len(changes)} split(s)")
    if out is not None:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(new)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
