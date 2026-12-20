import unittest

import numpy as np

from scorehalo.triage import BLANK, MIXED, analyze, should_recognize


def _page():
    return np.full((1100, 850, 3), 255, np.uint8)


class FaintBlankTests(unittest.TestCase):
    def test_faint_staves_are_not_blank(self):
        img = _page()
        for staff in range(6):
            for line in range(5):
                img[100 + staff * 160 + line * 10, 60:790] = 170
        stats = analyze(img)
        self.assertEqual(stats.label, MIXED)
        self.assertTrue(should_recognize(stats)[0])

    def test_white_page_stays_blank(self):
        self.assertEqual(analyze(_page()).label, BLANK)

    def test_single_stray_line_stays_blank(self):
        img = _page()
        img[500, 20:830] = 170
        self.assertEqual(analyze(img).label, BLANK)


if __name__ == "__main__":
    unittest.main()
