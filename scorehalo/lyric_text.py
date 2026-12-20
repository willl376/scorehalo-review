"""Drop OCR'd lyric text that engines export as free-text directions.

Engines such as Audiveris emit lyric lines as <direction><words> chunks with no
link to notes and with OCR errors. Those sit below the staff. This module removes
them (opt-in) and keeps expression terms and anything placed above the staff.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

XMLDECL = '<?xml version="1.0" encoding="UTF-8"?>\n'

_KEEP = re.compile(
    r"^\s*(?:rit(?:\.|ard(?:ando)?)?|rall(?:\.|entando)?|accel(?:\.|erando)?|"
    r"cresc(?:\.|endo)?|decresc(?:\.|endo)?|dim(?:\.|inuendo)?|a tempo|"
    r"ped(?:\.|al)?|simile|legato|staccato|8va|8vb|fine|coda|to coda|"
    r"d\.?\s?[sc]\.?(?:\s+al\s+\w+)?)\s*\.?\s*$",
    re.IGNORECASE,
)


def strip_lyric_text(xml: str) -> tuple[str, int]:
    """Return (xml, dropped). The input is returned unchanged when nothing drops."""
    root = ET.fromstring(xml)
    dropped = 0
    for part in root.iter("part"):
        for measure in part.findall("measure"):
            for direction in measure.findall("direction"):
                if direction.get("placement") != "below":
                    continue
                for dtype in direction.findall("direction-type"):
                    words = dtype.findall("words")
                    if not words or len(dtype) != len(words):
                        continue
                    if any(_KEEP.match(w.text or "") for w in words):
                        continue
                    direction.remove(dtype)
                    dropped += len(words)
                if direction.find("direction-type") is None and direction.find("sound") is None:
                    measure.remove(direction)
    if not dropped:
        return xml, 0
    ET.indent(root, space="  ")
    return XMLDECL + ET.tostring(root, encoding="unicode"), dropped
