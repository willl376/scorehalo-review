import unittest
import xml.etree.ElementTree as ET

from scorehalo.normalize import analyze


def _note(step, dur, voice, staff, chord=False, rest=False):
    pitch = "<rest/>" if rest else f"<pitch><step>{step}</step><octave>4</octave></pitch>"
    return (f"<note>{'<chord/>' if chord else ''}{pitch}<duration>{dur}</duration>"
            f"<voice>{voice}</voice><staff>{staff}</staff></note>")


def _bar(body):
    xml = ('<score-partwise><part id="P2"><measure number="1"><attributes><divisions>6</divisions>'
           f'</attributes>{body}</measure></part></score-partwise>')
    return ET.fromstring(xml)


def _short(root):
    return [(f["staff"], f["voice"]) for f in analyze(root) if f["code"] == "voice_short"]


class CoveredShortVoiceTests(unittest.TestCase):
    def test_gap_sounded_by_other_voice_is_not_flagged(self):
        body = (_note("G", 24, 1, 1) + "<backup><duration>24</duration></backup>"
                + _note("D", 12, 2, 1))
        self.assertEqual(_short(_bar(body)), [])

    def test_gap_with_nothing_sounding_is_flagged(self):
        body = (_note("G", 12, 1, 1) + "<backup><duration>12</duration></backup>"
                + _note("D", 12, 2, 1))
        self.assertEqual(sorted(_short(_bar(body))), [("1", "1"), ("1", "2")])

    def test_other_voice_rest_does_not_cover(self):
        body = (_note("G", 12, 1, 1) + _note("", 12, 1, 1, rest=True)
                + "<backup><duration>24</duration></backup>" + _note("D", 12, 2, 1))
        self.assertEqual(_short(_bar(body)), [("1", "2")])

    def test_other_staff_does_not_cover(self):
        body = (_note("G", 24, 1, 2) + "<backup><duration>24</duration></backup>"
                + _note("D", 12, 2, 1))
        self.assertEqual(_short(_bar(body)), [("1", "2")])

    def test_partial_cover_is_flagged(self):
        body = (_note("G", 6, 1, 1) + _note("A", 6, 1, 1) + "<backup><duration>12</duration></backup>"
                + _note("D", 6, 2, 1))
        self.assertEqual(sorted(_short(_bar(body))), [("1", "1"), ("1", "2")])


if __name__ == "__main__":
    unittest.main()
