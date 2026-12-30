import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from scorehalo.batch import PageOutcome, repair_odd_pages
from scorehalo.splitbars import split_merged_bars

ATTR = ("<attributes><divisions>6</divisions><time><beats>4</beats>"
        "<beat-type>4</beat-type></time>{staves}</attributes>")


def _n(dur, staff=1, voice=1, extra=""):
    return (f"<note><pitch><step>C</step><octave>4</octave></pitch>"
            f"<duration>{dur}</duration><voice>{voice}</voice>"
            f"<staff>{staff}</staff>{extra}</note>")


def _bar(n, body, first=False, staves=""):
    attrs = ATTR.format(staves=staves) if first else ""
    return f'<measure number="{n}">{attrs}{body}</measure>'


def _score(vocal, piano):
    return ('<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"/><score-part id="P2"/></part-list>'
            f'<part id="P1">{vocal}</part><part id="P2">{piano}</part>'
            "</score-partwise>")


def _end_positions(measure):
    pos = top = 0
    for e in measure:
        if e.tag == "note" and e.find("chord") is None:
            pos += int(e.find("duration").text)
        elif e.tag == "backup":
            pos -= int(e.find("duration").text)
        elif e.tag == "forward":
            pos += int(e.find("duration").text)
        top = max(top, pos)
    return top


SINGLE = "".join(_n(6) for _ in range(4))
DOUBLE = "".join(_n(6) for _ in range(8))
PIANO_DOUBLE = (DOUBLE + "<backup><duration>48</duration></backup>"
                + "".join(_n(12, staff=2, voice=5) for _ in range(4)))
PIANO_SINGLE = (SINGLE + "<backup><duration>24</duration></backup>"
                + "".join(_n(12, staff=2, voice=5) for _ in range(2)))


def _vocal(kinds):
    return "".join(_bar(i + 1, DOUBLE if k == 2 else SINGLE, i == 0)
                   for i, k in enumerate(kinds))


def _piano(kinds):
    return "".join(_bar(i + 1, PIANO_DOUBLE if k == 2 else PIANO_SINGLE,
                        i == 0, "<staves>2</staves>" if i == 0 else "")
                   for i, k in enumerate(kinds))


class SplitMergedBarsTests(unittest.TestCase):
    def test_two_staff_bar_is_split_with_backups(self):
        xml = _score(_vocal([1, 1, 1, 1, 1, 1, 1, 1]),
                     _piano([1, 2, 1, 1, 1, 1, 1]))
        new, found, changes = split_merged_bars(xml, apply=True)
        self.assertEqual(len(changes), 1)
        root = ET.fromstring(new)
        piano = root.findall("part")[1].findall("measure")
        self.assertEqual(len(piano), 8)
        for m in piano[1:3]:
            self.assertEqual(_end_positions(m), 24)
            staves = [e.find("staff").text for e in m.findall("note")]
            self.assertEqual(staves.count("1"), 4)
            self.assertEqual(staves.count("2"), 2)
        self.assertEqual([m.get("number") for m in piano],
                         [str(i) for i in range(1, 9)])

    def test_both_parts_merged_equal_counts_are_split(self):
        xml = _score(_vocal([1, 1, 2, 1, 1, 1]), _piano([1, 2, 1, 1, 1, 1]))
        new, found, changes = split_merged_bars(xml, apply=True)
        self.assertEqual(len(changes), 2)
        root = ET.fromstring(new)
        self.assertEqual([len(p.findall("measure")) for p in root.findall("part")],
                         [7, 7])

    def test_only_one_part_merged_equal_counts_left_alone(self):
        xml = _score(_vocal([1, 1, 2, 1, 1, 1]), _piano([1, 1, 1, 1, 1, 1]))
        new, found, changes = split_merged_bars(xml, apply=True)
        self.assertEqual(changes, [])
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0]["fixable"])

    def test_note_across_midpoint_is_not_split(self):
        body = _n(18) + _n(12) + _n(12) + _n(6)
        xml = _score(_bar(1, body, True), _piano([1]))
        new, found, changes = split_merged_bars(xml, apply=True)
        self.assertEqual((found, changes), ([], []))

    def test_too_many_candidates_left_alone(self):
        xml = _score(_vocal([2, 2, 2, 2]), _piano([2, 2, 2, 2]))
        new, found, changes = split_merged_bars(xml, apply=True)
        self.assertEqual(changes, [])
        self.assertTrue(found)

    def test_open_beam_is_cleaned_at_the_cut(self):
        beams = ["begin"] + ["continue"] * 6 + ["end"]
        body = "".join(_n(6, extra=f'<beam number="1">{b}</beam>') for b in beams)
        vocal = _bar(1, body, True) + "".join(
            _bar(i, SINGLE) for i in (2, 3, 4))
        xml = _score(vocal, _piano([1, 1, 1, 1, 1]))
        new, found, changes = split_merged_bars(xml, apply=True)
        self.assertEqual(len(changes), 1)
        root = ET.fromstring(new)
        first = root.findall("part")[0].findall("measure")[:2]
        for m in first:
            self.assertEqual(m.findall("note/beam"), [])


class SplitEveryPageTests(unittest.TestCase):
    def test_page_with_equal_counts_is_still_split(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "pages").mkdir()
        outcomes = []
        for i in (1, 2, 3):
            if i == 2:
                xml = _score(_vocal([1, 2, 1, 1]), _piano([2, 1, 1, 1]))
            else:
                xml = _score(_vocal([1, 1, 1, 1, 1]), _piano([1, 1, 1, 1, 1]))
            path = tmp / "pages" / f"page-{i:03d}.musicxml"
            path.write_text(xml, encoding="utf-8")
            outcomes.append(PageOutcome(index=i, source=str(path),
                                        musicxml_path=str(path), ok=True))
        logs = []
        with mock.patch("scorehalo.backends.get_backend",
                        side_effect=AssertionError("retry must not run")):
            out, notes = repair_odd_pages(
                outcomes, "homr", str(tmp), dpi=300, options={},
                raw_dir=str(tmp / "raw"), log=logs.append)
        root = ET.parse(tmp / "pages" / "page-002.musicxml").getroot()
        self.assertEqual([len(p.findall("measure")) for p in root.findall("part")],
                         [5, 5])
        self.assertIn("split 2 merged bar", notes[2])


if __name__ == "__main__":
    unittest.main()
