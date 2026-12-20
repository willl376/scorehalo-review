import unittest

from scorehalo import render

_NOTE = ("<note><pitch><step>C</step><octave>4</octave></pitch>"
         "<duration>4</duration><type>whole</type></note>")
_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<score-partwise version="4.0"><part-list><score-part id="P1">'
    "<part-name>x</part-name></score-part></part-list><part id=\"P1\">"
    '<measure number="1"><attributes><divisions>1</divisions>'
    "<key><fifths>0</fifths></key><time><beats>4</beats><beat-type>4</beat-type></time>"
    "<clef><sign>G</sign><line>2</line></clef></attributes>" + _NOTE + "</measure>"
    '<measure number="2"><print new-page="yes"/>' + _NOTE + "</measure>"
    "</part></score-partwise>"
)


@unittest.skipUnless(render.available(), "Verovio not installed")
class RenderBreaksTests(unittest.TestCase):
    def test_default_honours_encoded_page_breaks(self):
        self.assertEqual(len(render.render_svgs(_XML)), 2)

    def test_auto_ignores_page_breaks(self):
        self.assertEqual(len(render.render_svgs(_XML, {"breaks": "auto"})), 1)


if __name__ == "__main__":
    unittest.main()
