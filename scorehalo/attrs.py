"""Hoist late clef/key/time declarations into bar 1 and drop repeated ones."""
from __future__ import annotations

import copy
import xml.etree.ElementTree as ET

_ORDER = ["divisions", "key", "time", "staves", "part-symbol", "instruments",
          "clef", "staff-details", "transpose", "directive", "measure-style"]


def _sig(elem: ET.Element) -> bytes:
    clone = copy.deepcopy(elem)
    clone.tail = None
    return ET.tostring(clone)


def _insert(attrs: ET.Element, elem: ET.Element) -> None:
    if elem.tag not in _ORDER:
        attrs.append(elem)
        return
    order = _ORDER.index(elem.tag)
    pos = len(attrs)
    for i, child in enumerate(attrs):
        if child.tag in _ORDER and _ORDER.index(child.tag) <= order:
            pos = i + 1
    attrs.insert(pos, elem)


def normalize_attributes(result: ET.Element) -> tuple[int, int]:
    """Edit the joined score in place; return (moved, removed) counts."""
    moved = removed = 0
    for part in result.findall("part"):
        measures = part.findall("measure")
        if not measures:
            continue
        first = measures[0].find("attributes")
        if first is None:
            first = ET.Element("attributes")
            measures[0].insert(0, first)
        for tag in ("key", "time", "clef"):
            if first.findall(tag):
                continue
            for measure in measures[1:]:
                attrs = measure.find("attributes")
                found = attrs.findall(tag) if attrs is not None else []
                if found:
                    for elem in found:
                        _insert(first, copy.deepcopy(elem))
                        moved += 1
                    break
        state: dict[tuple[str, str | None], bytes] = {}
        for index, measure in enumerate(measures):
            for attrs in measure.findall("attributes"):
                for child in list(attrs):
                    if child.tag not in ("clef", "key", "time"):
                        continue
                    key = (child.tag, child.get("number"))
                    sig = _sig(child)
                    if state.get(key) == sig and not (index == 0 and attrs is first):
                        attrs.remove(child)
                        removed += 1
                    else:
                        state[key] = sig
                if len(attrs) == 0:
                    measure.remove(attrs)
    return moved, removed
