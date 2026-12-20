import unittest

import numpy as np

from scorehalo import triage


def _page(staff_gray=None, seed=0):
    img = np.full((1650, 1275, 3), 255, np.uint8)
    rng = np.random.default_rng(seed)
    if staff_gray is not None:
        for top in range(150, 1500, 220):
            for k in range(5):
                img[top + k * 12, 100:1175] = staff_gray
        for _ in range(120):
            y = 150 + 220 * int(rng.integers(0, 6)) + int(rng.integers(0, 48))
            x = int(rng.integers(120, 1150))
            img[y:y + 10, x:x + 14] = 0
    else:
        for y in range(150, 1500, 40):
            x = 100
            while x < 1100:
                w = int(rng.integers(6, 14))
                img[y:y + 14, x:x + w] = 0
                x += w + int(rng.integers(5, 12))
    return img


class FaintStaffTests(unittest.TestCase):
    def test_gray_staff_lines_are_kept(self):
        s = triage.analyze(_page(staff_gray=190))
        self.assertNotEqual(s.label, triage.TEXT)
        self.assertTrue(triage.should_recognize(s, skip_text=True)[0])

    def test_plain_text_stays_text(self):
        s = triage.analyze(_page())
        self.assertEqual(s.label, triage.TEXT)
        self.assertFalse(triage.should_recognize(s, skip_text=True)[0])


if __name__ == "__main__":
    unittest.main()
