import os
import stat
import tempfile
import unittest
from pathlib import Path

from scorehalo.storage import atomic_text


class AtomicModeTests(unittest.TestCase):
    def test_new_file_honours_umask(self):
        old = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "a.txt"
                atomic_text(p, "x")
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o644)
        finally:
            os.umask(old)

    def test_replace_keeps_existing_mode(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"
            p.write_text("old", encoding="utf-8")
            os.chmod(p, 0o640)
            atomic_text(p, "new")
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o640)
            self.assertEqual(p.read_text(encoding="utf-8"), "new")


if __name__ == "__main__":
    unittest.main()
