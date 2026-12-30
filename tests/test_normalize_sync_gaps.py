import unittest
import xml.etree.ElementTree as ET

from scorehalo import normalize as N


def _note(dur, voice, staff="1", step="C"):
    return (f"<note><pitch><step>{step}</step><octave>4</octave></pitch><duration>{dur}</duration>"
            f"<voice>{voice}</voice><type>quarter</type><staff>{staff}</staff></note>")


def _bar(*lanes):
    body = "<backup><duration>{}</duration></backup>"
    parts = []
    for i, (xml, length) in enumerate(lanes):
        if i:
            parts.append(body.format(prev))
        parts.append(xml)
        prev = length
    return ('<score-partwise><part id="P1"><measure number="1"><attributes><divisions>6</divisions>'
            '<time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
            + "".join(parts) + "</measure></part></score-partwise>")


FWD = "<forward><duration>{}</duration></forward>"


class SynchronizedGapTests(unittest.TestCase):
    def run_fix(self, xml, repair=True):
        root = ET.fromstring(xml)
        changes = N.apply_safe_fixes(root, repair_gaps=repair)
        return root, [c for c in changes if c["code"] != "pad_voice"]

    def test_shared_gap_removed_from_every_lane(self):
        lane1 = _note(12, 1) + FWD.format(6) + _note(12, 1)
        lane2 = _note(12, 2) + FWD.format(6) + _note(12, 2)
        root, changes = self.run_fix(_bar((lane1, 30), (lane2, 30)))
        self.assertEqual([c["code"] for c in changes], ["remove_gap", "remove_gap"])
        self.assertEqual(N.analyze(root), [])

    def test_leading_forward_is_shortened_when_lane_has_no_matching_gap(self):
        lane1 = _note(12, 1) + FWD.format(6) + _note(12, 1)
        lane2 = FWD.format(12) + _note(6, 2) + _note(12, 2)
        root, changes = self.run_fix(_bar((lane1, 30), (lane2, 30)))
        self.assertEqual(sorted(c["code"] for c in changes), ["remove_gap", "shorten_gap"])
        self.assertEqual(N.analyze(root), [])

    def test_different_overshoot_is_left_alone(self):
        lane1 = _note(12, 1) + FWD.format(6) + _note(12, 1)
        lane2 = _note(12, 2) + FWD.format(3) + _note(12, 2)
        root, changes = self.run_fix(_bar((lane1, 30), (lane2, 27)))
        self.assertEqual(changes, [])
        self.assertEqual(len(N.analyze(root)), 2)

    def test_single_over_lane_is_left_alone(self):
        lane1 = _note(12, 1) + FWD.format(6) + _note(12, 1)
        lane2 = _note(12, 2) + _note(12, 2)
        _, changes = self.run_fix(_bar((lane1, 30), (lane2, 24)))
        self.assertEqual(changes, [])

    def test_lane_without_any_gap_blocks_the_fix(self):
        lane1 = _note(12, 1) + FWD.format(6) + _note(12, 1)
        lane2 = _note(12, 2) + _note(18, 2)
        _, changes = self.run_fix(_bar((lane1, 30), (lane2, 30)))
        self.assertFalse([c for c in changes if c["code"] in ("remove_gap", "shorten_gap")])

    def test_report_only_mode_changes_nothing(self):
        lane1 = _note(12, 1) + FWD.format(6) + _note(12, 1)
        lane2 = _note(12, 2) + FWD.format(6) + _note(12, 2)
        _, changes = self.run_fix(_bar((lane1, 30), (lane2, 30)), repair=False)
        self.assertEqual(changes, [])


if __name__ == "__main__":
    unittest.main()
