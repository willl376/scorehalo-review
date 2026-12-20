"""Cross-part meter agreement test. Read-only checks; nothing is repaired."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

from scorehalo.part_checks import part_checks


def score(*sigs):
    parts = []
    for i, sig in enumerate(sigs, 1):
        time = ""
        if sig:
            beats, beat_type = sig
            time = f"<time><beats>{beats}</beats><beat-type>{beat_type}</beat-type></time>"
        parts.append(
            f'<part id="P{i}"><measure number="1"><attributes>'
            f"<divisions>1</divisions>{time}</attributes></measure></part>"
        )
    return ET.fromstring("<score-partwise>" + "".join(parts) + "</score-partwise>")


def codes(root):
    return [f["code"] for f in part_checks(root)]


class MeterAgreementTests(unittest.TestCase):
    def test_cut_time_vs_common_time_is_flagged(self):
        self.assertIn("meter_disagreement", codes(score(("4", "4"), ("2", "2"))))

    def test_matching_signatures_are_quiet(self):
        self.assertNotIn("meter_disagreement", codes(score(("2", "2"), ("2", "2"))))

    def test_part_without_signature_is_not_compared(self):
        self.assertNotIn("meter_disagreement", codes(score(("4", "4"), None)))


if __name__ == "__main__":
    unittest.main()
