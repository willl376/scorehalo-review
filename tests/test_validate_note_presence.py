"""Regression tests for document-level note presence."""

import unittest

from scorehalo.validate import validate_musicxml


def make_score(measures):
    return (
        '<score-partwise version="4.0">'
        '<part-list>'
        '<score-part id="P1"><part-name>Test</part-name></score-part>'
        '</part-list>'
        '<part id="P1">' + measures + '</part>'
        '</score-partwise>'
    )


REST_MEASURE = """
<measure number="2">
  <attributes><divisions>1</divisions></attributes>
  <note>
    <rest/>
    <duration>4</duration>
    <type>whole</type>
  </note>
</measure>
"""


class NotePresenceTests(unittest.TestCase):
    def test_document_without_notes_is_rejected(self):
        text = make_score('<measure number="1"/>')
        problems = validate_musicxml(text)
        self.assertTrue(
            problems,
            "A document with no note elements should be rejected",
        )

    def test_rest_only_document_is_accepted(self):
        self.assertEqual(validate_musicxml(make_score(REST_MEASURE)), [])

    def test_empty_measure_with_music_elsewhere_is_accepted(self):
        text = make_score('<measure number="1"/>' + REST_MEASURE)
        self.assertEqual(validate_musicxml(text), [])


if __name__ == "__main__":
    unittest.main()
