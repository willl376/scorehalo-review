import unittest
import xml.etree.ElementTree as ET

from scorehalo.join import join_musicxml


def _doc(spec):
    parts = "".join(
        f'<part id="{pid}">' + "".join(
            f'<measure number="{i}"><attributes><divisions>1</divisions>'
            "<clef><sign>G</sign><line>2</line></clef></attributes>"
            f"<note><pitch><step>{step}</step><octave>4</octave></pitch>"
            "<duration>4</duration><type>whole</type></note></measure>"
            for i, step in enumerate(steps, 1)
        ) + "</part>"
        for pid, steps in spec
    )
    plist = "".join(
        f'<score-part id="{pid}"><part-name>{pid}</part-name></score-part>'
        for pid, _ in spec
    )
    return f'<score-partwise version="4.0"><part-list>{plist}</part-list>{parts}</score-partwise>'


def _parts(xml):
    root = ET.fromstring(xml)
    return {p.get("id"): p.findall("measure") for p in root.findall("part")}


class JoinPaddingTests(unittest.TestCase):
    def test_part_absent_from_first_document_is_padded_at_start(self):
        first = _doc([("P1", "CC"), ("P2", "CC")])
        second = _doc([("P1", "DDD"), ("P2", "DDD"), ("P3", "DDD")])
        parts = _parts(join_musicxml([first, second]))
        self.assertEqual({k: len(v) for k, v in parts.items()}, {"P1": 5, "P2": 5, "P3": 5})
        self.assertEqual([m.get("number") for m in parts["P3"]], ["1", "2", "3", "4", "5"])
        self.assertEqual([len(m.findall("note")) for m in parts["P3"]], [0, 0, 1, 1, 1])

    def test_part_absent_from_last_document_is_padded_at_end(self):
        first = _doc([("P1", "CC"), ("P2", "CC"), ("P3", "CC")])
        second = _doc([("P1", "DD"), ("P2", "DD")])
        parts = _parts(join_musicxml([first, second]))
        self.assertEqual({k: len(v) for k, v in parts.items()}, {"P1": 4, "P2": 4, "P3": 4})
        self.assertEqual([len(m.findall("note")) for m in parts["P3"]], [1, 1, 0, 0])
        self.assertIsNotNone(parts["P3"][2].find("print"))


if __name__ == "__main__":
    unittest.main()
