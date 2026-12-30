import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from scorehalo.batch import PageOutcome, repair_odd_pages

ATTR = ("<attributes><divisions>6</divisions><time><beats>4</beats>"
        "<beat-type>4</beat-type></time>{staves}</attributes>")


def _note(dur, staff=1, voice=1):
    return (f"<note><pitch><step>C</step><octave>4</octave></pitch>"
            f"<duration>{dur}</duration><voice>{voice}</voice>"
            f"<staff>{staff}</staff></note>")


def _bar(n, notes, first=False, staves=""):
    attrs = ATTR.format(staves=staves) if first else ""
    return f'<measure number="{n}">{attrs}{notes}</measure>'


def _page(vocal_bars, piano_bars):
    one = "".join(_note(6) for _ in range(4))
    two = "".join(_note(6) for _ in range(8))
    v = "".join(_bar(i + 1, two if b == 2 else one, i == 0)
                for i, b in enumerate(vocal_bars))
    p = "".join(_bar(i + 1, one, i == 0, "<staves>2</staves>" if i == 0 else "")
                for i in range(piano_bars))
    return ('<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"><part-name>Voice</part-name></score-part><score-part id="P2"><part-name>Piano</part-name></score-part></part-list>'
            f'<part id="P1">{v}</part><part id="P2">{p}</part></score-partwise>')


class SplitBeforeRetryTests(unittest.TestCase):
    def _run(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "pages").mkdir()
        outcomes = []
        for i in (1, 2, 3):
            vb = [1, 2, 1] if i == 2 else [1, 1, 1, 1]
            path = tmp / "pages" / f"page-{i:03d}.musicxml"
            path.write_text(_page(vb, 4), encoding="utf-8")
            outcomes.append(PageOutcome(
                index=i, source=str(path), musicxml_path=str(path), ok=True))
        logs = []
        with mock.patch("scorehalo.backends.get_backend",
                        side_effect=AssertionError("retry must not run")):
            out, notes = repair_odd_pages(
                outcomes, "homr", str(tmp), dpi=300, options={},
                raw_dir=str(tmp / "raw"), log=logs.append)
        return tmp, out, notes, logs

    def test_merged_bar_is_split_and_no_retry(self):
        tmp, out, notes, logs = self._run()
        root = ET.parse(tmp / "pages" / "page-002.musicxml").getroot()
        counts = [len(p.findall("measure")) for p in root.findall("part")]
        self.assertEqual(counts, [4, 4])
        self.assertIn("split 1 merged bar", notes[2])
        self.assertTrue((tmp / "pages" / "raw" / "page-002.musicxml").is_file())
        self.assertFalse(any("retrying" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
