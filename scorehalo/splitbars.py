"""Split a bar that holds two bars of music because HOMR missed a barline.

Report-first. A bar is split only when ALL of these hold:
  - it is in a part with exactly one staff/voice, no backup/forward
  - its length is exactly twice the meter
  - a note starts exactly at the midpoint (nothing is cut or retimed)
  - splitting makes the part's bar count equal the other parts' count
Anything else is left alone and reported. Standalone:
  python -m scorehalo.splitbars IN.musicxml [--apply OUT.musicxml]
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET

KEEP_WITH_NOTE = ("direction", "harmony")


def _int(el, tag, default=0):
    f = el.find(tag)
    try:
        return int(f.text) if f is not None and f.text else default
    except ValueError:
        return default


def _txt(el, tag, default):
    f = el.find(tag)
    return f.text.strip() if f is not None and f.text else default


def _candidate(m, expected):
    """Return the child index where the second bar starts, or None."""
    keys, t, cut = set(), 0, None
    kids = list(m)
    for i, el in enumerate(kids):
        if el.tag in ("backup", "forward"):
            return None
        if el.tag != "note":
            continue
        if el.find("grace") is not None:
            continue
        keys.add((_txt(el, "staff", "1"), _txt(el, "voice", "1")))
        if el.find("chord") is None:
            if t == expected and cut is None:
                cut = i
            t += _int(el, "duration")
    if len(keys) != 1 or t != 2 * expected or cut is None:
        return None
    while cut > 0 and (kids[cut - 1].tag in KEEP_WITH_NOTE or (
            kids[cut - 1].tag == "note" and kids[cut - 1].find("grace") is not None)):
        cut -= 1
    return cut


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
    findings, changes = [], []
    for part in parts:
        pid = part.get("id")
        cands = []
        for m, expected in _walk(part):
            if m.get("implicit") == "yes":
                continue
            cut = _candidate(m, expected)
            if cut is not None:
                cands.append((m, cut))
        if not cands:
            continue
        others = [n for k, n in counts.items() if k != pid]
        ok = bool(others) and all(counts[pid] + len(cands) == n for n in others)
        for m, _ in cands:
            findings.append({"code": "merged_bar", "part": pid,
                             "measure": m.get("number"), "fixable": ok})
        if not (apply and ok):
            continue
        for m, cut in cands:
            kids = list(m)
            new = ET.Element("measure")
            for el in kids[cut:]:
                m.remove(el)
                new.append(el)
            part.insert(list(part).index(m) + 1, new)
            changes.append({"code": "split_bar", "part": pid, "measure": m.get("number")})
        for i, m in enumerate(part.findall("measure"), 1):
            m.set("number", str(i))
    if apply and changes:
        ET.indent(root, space="  ")
        head = '<?xml version="1.0" encoding="UTF-8"?>\n'
        head += (doctype.group(0) + "\n") if doctype else ""
        xml_text = head + ET.tostring(root, encoding="unicode")
    return xml_text, findings, changes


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
