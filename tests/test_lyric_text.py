import inspect
import unittest
import xml.etree.ElementTree as ET

from scorehalo.lyric_text import strip_lyric_text
from scorehalo.pipeline import run_pipeline


def _dir(text, placement):
    return (
        f'<direction placement="{placement}"><direction-type>'
        f'<words default-y="-80">{text}</words></direction-type>'
        "<staff>1</staff></direction>"
    )


def _doc(*directions):
    return (
        '<score-partwise version="4.0"><part-list><score-part id="P1">'
        "<part-name>P</part-name></score-part></part-list>"
        '<part id="P1"><measure number="1">'
        + "".join(directions)
        + "<note><pitch><step>C</step><octave>4</octave></pitch>"
        "<duration>4</duration></note></measure></part></score-partwise>"
    )


def _texts(xml):
    return [w.text for w in ET.fromstring(xml).iter("words")]


class LyricTextTests(unittest.TestCase):
    def test_drops_below_lyric_chunks(self):
        out, n = strip_lyric_text(_doc(_dir("A -", "below"), _dir("man-ger, No", "below")))
        self.assertEqual(n, 2)
        self.assertEqual(_texts(out), [])
        self.assertEqual(len(ET.fromstring(out).findall(".//direction")), 0)

    def test_keeps_above_directions_and_returns_input_unchanged(self):
        doc = _doc(_dir("Joyously", "above"))
        out, n = strip_lyric_text(doc)
        self.assertEqual(n, 0)
        self.assertEqual(out, doc)

    def test_mixed_keeps_only_the_tempo_word(self):
        out, n = strip_lyric_text(
            _doc(_dir("Joyously", "above"), _dir("gels we", "below"), _dir("have,_ heard", "below"))
        )
        self.assertEqual(n, 2)
        self.assertEqual(_texts(out), ["Joyously"])

    def test_keeps_expression_terms_below(self):
        doc = _doc(_dir("rit.", "below"), _dir("cresc.", "below"), _dir("Ped.", "below"))
        out, n = strip_lyric_text(doc)
        self.assertEqual(n, 0)
        self.assertEqual(out, doc)

    def test_keeps_other_direction_types_in_the_same_direction(self):
        doc = _doc(
            '<direction placement="below"><direction-type><words>la</words></direction-type>'
            "<direction-type><dynamics><p/></dynamics></direction-type><staff>1</staff></direction>"
        )
        out, n = strip_lyric_text(doc)
        self.assertEqual(n, 1)
        root = ET.fromstring(out)
        self.assertEqual(len(root.findall(".//dynamics")), 1)
        self.assertEqual(_texts(out), [])

    def test_notes_are_untouched(self):
        out, _ = strip_lyric_text(_doc(_dir("lay,", "below")))
        self.assertEqual(len(ET.fromstring(out).findall(".//note")), 1)

    def test_pipeline_flag_defaults_off(self):
        param = inspect.signature(run_pipeline).parameters["drop_lyric_text"]
        self.assertIs(param.default, False)

    def test_cli_flag_parses(self):
        from scorehalo.cli import build_parser

        on = build_parser().parse_args(["run", "x.pdf", "--drop-lyric-text"])
        off = build_parser().parse_args(["run", "x.pdf"])
        self.assertTrue(on.drop_lyric_text)
        self.assertFalse(off.drop_lyric_text)


if __name__ == "__main__":
    unittest.main()
