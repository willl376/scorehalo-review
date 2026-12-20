import unittest

from scorehalo import clefs


class CompareErrorTests(unittest.TestCase):
    def test_unparseable_inputs_are_not_identical(self):
        r = clefs.compare_clef_maps("<broken", "<also broken")
        self.assertFalse(r["declarations_identical"])
        self.assertTrue(r["a_errors"] and r["b_errors"])


if __name__ == "__main__":
    unittest.main()
