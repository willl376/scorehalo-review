import unittest
import xml.etree.ElementTree as ET

from scorehalo import attrs


class InsertOrderTests(unittest.TestCase):
    def test_key_goes_before_clef(self):
        a = ET.fromstring("<attributes><clef><sign>G</sign></clef></attributes>")
        attrs._insert(a, ET.fromstring("<key><fifths>1</fifths></key>"))
        self.assertEqual([c.tag for c in a], ["key", "clef"])

    def test_clef_goes_after_divisions(self):
        a = ET.fromstring("<attributes><divisions>1</divisions></attributes>")
        attrs._insert(a, ET.fromstring("<clef><sign>G</sign></clef>"))
        self.assertEqual([c.tag for c in a], ["divisions", "clef"])


if __name__ == "__main__":
    unittest.main()
