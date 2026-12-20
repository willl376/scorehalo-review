import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scorehalo import pipeline
from scorehalo.backends import BackendError


class BackendFirstTests(unittest.TestCase):
    def test_unavailable_backend_fails_before_ingest(self):
        fake = mock.Mock()
        fake.is_available.return_value = False
        with tempfile.TemporaryDirectory() as d:
            work = Path(d) / "w"
            with mock.patch.object(pipeline, "get_backend", return_value=fake), \
                 mock.patch.object(pipeline, "ingest") as ing:
                with self.assertRaises(BackendError):
                    pipeline.run_pipeline(["x.pdf"], work, engine="nope")
                ing.assert_not_called()
            self.assertFalse(work.exists())


if __name__ == "__main__":
    unittest.main()
