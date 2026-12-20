import unittest

from scorehalo.verification import verify_musicxml

_NOTE = ("<note><pitch><step>C</step><octave>4</octave></pitch>"
         "<duration>4</duration></note>")
_XML = (
    '<score-partwise version="4.0"><part-list><score-part id="P1">'
    "<part-name>x</part-name></score-part></part-list><part id=\"P1\">"
    '<measure number="1">' + _NOTE * 3 + "</measure>"
    '<measure number="2">' + _NOTE * 2 + "</measure>"
    "</part></score-partwise>"
)


class DurationDedupeTests(unittest.TestCase):
    def test_one_unassessed_warning_per_measure(self):
        findings = verify_musicxml(_XML)["findings"]
        hits = [f for f in findings if f["code"] == "duration_unassessed"]
        self.assertEqual(sorted(f["measure"] for f in hits), ["1", "2"])


if __name__ == "__main__":
    unittest.main()
