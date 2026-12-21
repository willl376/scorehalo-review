import sys
import unittest

from scorehalo.backends._exec import _tail, run
from scorehalo.backends.base import BackendError, BackendUnavailable


class ExecHardeningTests(unittest.TestCase):
    def test_missing_executable_is_backend_unavailable(self):
        with self.assertRaises(BackendUnavailable):
            run(["/nonexistent/scorehalo-no-such-tool"], engine="demo")

    def test_timeout_error_keeps_partial_output(self):
        code = "import time; print('hello-partial', flush=True); time.sleep(10)"
        with self.assertRaises(BackendError) as ctx:
            run([sys.executable, "-c", code], engine="demo", timeout=2)
        self.assertIn("exceeded", str(ctx.exception))
        self.assertIn("hello-partial", str(ctx.exception))

    def test_undecodable_output_does_not_crash(self):
        code = "import sys; sys.stdout.buffer.write(b'ok\\xff\\xfe')"
        proc = run([sys.executable, "-c", code], engine="demo", timeout=30)
        self.assertTrue(proc.stdout.startswith("ok"))

    def test_tail_handles_none_bytes_and_long_text(self):
        self.assertEqual(_tail(None), "")
        self.assertEqual(_tail(b" abc "), "abc")
        self.assertEqual(len(_tail("x" * 900)), 500)


if __name__ == "__main__":
    unittest.main()
