"""Merge one-staff parts into multi-staff parts so every page shares one layout.

homr sometimes returns a piano grand staff as two one-staff parts.  Joining by
staff count then opens extra tracks.  normalise_pages() regroups such pages to
match the book's usual layout before join_musicxml() assigns tracks.
"""
from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from collections import Counter
from fractions import Fraction


def _ln(tag):
    return tag.rsplit("}", 1)[-1]


def _kids(el, name):
    return [c for c in el if _ln(c.tag) == name]


def _staves(part):
    n = 1
    for el in part.iter():
        if _ln(el.tag) in ("staves", "staff"):
            text = (el.text or "").strip()
            if text.isdigit():
                n = max(n, int(text))
    return n


def _divisions(part):
    for el in part.iter():
        if _ln(el.tag) == "divisions" and (el.text or "").strip():
            return Fraction(el.text.strip())
    return None


def _group(counts, ref):
    groups, i = [], 0
    for want in ref:
        total, grp = 0, []
        while i < len(counts) and total < want:
            total += counts[i]
            grp.append(i)
            i += 1
        if total != want:
            return None
        groups.append(grp)
    return groups if i == len(counts) else None


def _cursor(measure):
    cur = Fraction(0)
    for el in measure:
        t = _ln(el.tag)
        d = el.find("duration")
        if d is None or not (d.text or "").strip():
            continue
        if t == "note":
            names = {_ln(c.tag) for c in el}
            if "grace" in names or "chord" in names:
                continue
            cur += Fraction(d.text.strip())
        elif t == "forward":
            cur += Fraction(d.text.strip())
        elif t == "backup":
            cur -= Fraction(d.text.strip())
    return cur


def _shift_staff(el, offset):
    staff = el.find("staff")
    if staff is not None and (staff.text or "").strip().isdigit():
        staff.text = str(int(staff.text.strip()) + offset)
        return
    if _ln(el.tag) != "note":
        return
    new = ET.Element("staff")
    new.text = str(offset + 1)
    at = len(el)
    for i, c in enumerate(el):
        if _ln(c.tag) in ("beam", "notations", "lyric", "play"):
            at = i
            break
    el.insert(at, new)


def _shift_voice(note, offset):
    voice = note.find("voice")
    if voice is not None and (voice.text or "").strip().isdigit():
        voice.text = str(int(voice.text.strip()) + 4 * offset)


def _set_staves(part, total):
    first = _kids(part, "measure")[0]
    atts = _kids(first, "attributes")
    if not atts:
        return
    att = atts[0]
    found = att.find("staves")
    if found is not None:
        found.text = str(total)
        return
    new = ET.Element("staves")
    new.text = str(total)
    at = 0
    for i, c in enumerate(att):
        if _ln(c.tag) in ("footnote", "level", "divisions", "key", "time"):
            at = i + 1
    att.insert(at, new)


def _merge_into(a, b, offset):
    for am, bm in zip(_kids(a, "measure"), _kids(b, "measure")):
        trailing = []
        while len(am) and _ln(am[-1].tag) == "barline":
            trailing.insert(0, am[-1])
            am.remove(am[-1])
        cur = _cursor(am)
        if cur > 0:
            bk = ET.SubElement(am, "backup")
            ET.SubElement(bk, "duration").text = str(
                int(cur) if cur.denominator == 1 else float(cur)
            )
        for el in bm:
            t = _ln(el.tag)
            if t == "note":
                new = copy.deepcopy(el)
                _shift_staff(new, offset)
                _shift_voice(new, offset)
                am.append(new)
            elif t == "direction":
                new = copy.deepcopy(el)
                _shift_staff(new, offset)
                am.append(new)
            elif t == "attributes":
                clefs = [c for c in el if _ln(c.tag) == "clef"]
                if clefs:
                    att = ET.SubElement(am, "attributes")
                    for c in clefs:
                        nc = copy.deepcopy(c)
                        nc.set("number", str(offset + int(c.get("number", "1"))))
                        att.append(nc)
        for t in trailing:
            am.append(t)


def normalise_pages(roots):
    """Regroup one-staff parts on odd pages; returns how many pages changed."""
    layouts = [tuple(_staves(p) for p in _kids(r, "part")) for r in roots]
    if len(set(layouts)) < 2:
        return 0
    total = Counter(sum(l) for l in layouts).most_common(1)[0][0]
    cands = [l for l in layouts if sum(l) == total]
    ref = min(set(cands), key=lambda l: (len(l), -cands.count(l)))
    changed = 0
    for root, layout in zip(roots, layouts):
        if layout == ref or sum(layout) != total:
            continue
        groups = _group(list(layout), ref)
        if groups is None:
            continue
        parts = _kids(root, "part")
        ok = True
        for grp in groups:
            lead = parts[grp[0]]
            n = len(_kids(lead, "measure"))
            for i in grp[1:]:
                if len(_kids(parts[i], "measure")) != n or _divisions(parts[i]) != _divisions(lead):
                    ok = False
        if not ok:
            continue
        plist = _kids(root, "part-list")
        for grp in groups:
            lead = parts[grp[0]]
            offset = layout[grp[0]]
            for i in grp[1:]:
                _merge_into(lead, parts[i], offset)
                offset += layout[i]
                pid = parts[i].get("id")
                root.remove(parts[i])
                for pl in plist:
                    for sp in _kids(pl, "score-part"):
                        if sp.get("id") == pid:
                            pl.remove(sp)
            if len(grp) > 1:
                _set_staves(lead, sum(layout[i] for i in grp))
        changed += 1
    return changed
