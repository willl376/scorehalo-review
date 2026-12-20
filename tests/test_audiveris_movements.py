import tempfile
import unittest
import zipfile
from pathlib import Path

from scorehalo.backends.audiveris_backend import _combine, _find_outputs


def _write_mxl(path, step):
    xml = (
        '<score-partwise version="4.0"><part-list><score-part id="P1">'
        "<part-name>x</part-name></score-part></part-list>"
        '<part id="P1"><measure number="1"><attributes><divisions>1</divisions>'
        "<clef><sign>G</sign><line>2</line></clef></attributes>"
        f"<note><pitch><step>{step}</step><octave>4</octave></pitch>"
        "<duration>4</duration><type>whole</type></note></measure></part></score-partwise>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("score.xml", xml)


class MovementTests(unittest.TestCase):
    def test_two_movements_are_joined_in_order(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_mxl(out / "page-0001.mvt2.mxl", "D")
            _write_mxl(out / "page-0001.mvt1.mxl", "C")
            _write_mxl(out / "other.mxl", "G")
            paths = _find_outputs(out, "page-0001")
            self.assertEqual([p.name for p in paths],
                             ["page-0001.mvt1.mxl", "page-0001.mvt2.mxl"])
            xml, warnings = _combine(paths)
            self.assertEqual(xml.count("<measure "), 2)
            self.assertLess(xml.index("<step>C"), xml.index("<step>D"))
            self.assertEqual(len(warnings), 1)

    def test_single_output_has_no_warning(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_mxl(out / "page-0001.mxl", "C")
            xml, warnings = _combine(_find_outputs(out, "page-0001"))
            self.assertIn("<measure ", xml)
            self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
